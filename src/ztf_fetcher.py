"""ZTF light curve fetcher with adaptive concurrency, retries, caching, and time-budget control."""

from __future__ import annotations

import logging
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from tqdm import tqdm

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


@dataclass
class FetchStats:
    """Summary statistics for a ZTF light curve download run."""

    total_requested: int = 0
    downloaded: int = 0
    cached: int = 0
    empty: int = 0
    failed: int = 0
    skipped_deadline: int = 0
    failed_source_ids: list[str] = field(default_factory=list)


class _AdaptiveRateLimiter:
    """Thread-safe adaptive rate limiter: speeds up when IRSA is healthy, backs off on 429/504."""

    def __init__(self, min_interval_sec: float, jitter_sec: float = 0.0, max_interval_sec: float = 1.5) -> None:
        self._base_interval = max(0.0, float(min_interval_sec))
        self._cur_interval = self._base_interval
        self._max_interval = max(self._base_interval, float(max_interval_sec))
        self._jitter = max(0.0, float(jitter_sec))
        self._lock = threading.Lock()
        self._last_time = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            target_gap = self._cur_interval + random.uniform(0.0, self._jitter)
            wait_for = target_gap - (now - self._last_time)
            if wait_for > 0:
                time.sleep(wait_for)
            self._last_time = time.monotonic()

    def penalize(self) -> None:
        with self._lock:
            self._cur_interval = min(self._max_interval, max(0.25, self._cur_interval * 1.6))

    def reward(self) -> None:
        with self._lock:
            if self._cur_interval > self._base_interval:
                self._cur_interval = max(self._base_interval, self._cur_interval * 0.92)


class ZTFFetcher:
    """Downloads and locally caches ZTF light curves from the NASA IRSA API."""

    def __init__(self, config: dict[str, Any], force_refresh: bool = False) -> None:
        ztf_cfg = config["ztf"]
        self.api_base_url: str = str(ztf_cfg["api_base_url"])
        self.search_radius_deg: float = float(ztf_cfg.get("search_radius_deg", 0.00042))
        self.bad_catflags_mask: int = int(ztf_cfg["bad_catflags_mask"])
        self.max_workers: int = int(ztf_cfg.get("max_workers", 5))
        self.request_timeout_sec: float = float(ztf_cfg.get("request_timeout_sec", 45))
        self.max_retries: int = int(ztf_cfg.get("max_retries", 5))
        self.backoff_base_sec: float = float(ztf_cfg.get("backoff_base_sec", 1.5))
        self.backoff_max_sec: float = float(ztf_cfg.get("backoff_max_sec", 25.0))
        self.force_refresh: bool = force_refresh

        self.cache_dir = Path(config["paths"]["raw_ztf_dir"])
        self.cache_dir.mkdir(parents=True, exist_ok=True)

        self._rate_limiter = _AdaptiveRateLimiter(
            min_interval_sec=float(ztf_cfg.get("min_request_interval_sec", 0.12)),
            jitter_sec=float(ztf_cfg.get("request_jitter_sec", 0.10)),
        )
        self._thread_local = threading.local()

    def _get_session(self) -> requests.Session:
        session = getattr(self._thread_local, "session", None)
        if session is None:
            session = requests.Session()
            adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
            session.mount("https://", adapter)
            session.headers.update({"User-Agent": "ztf-variable-star-pipeline/2.0"})
            self._thread_local.session = session
        return session

    def build_url(self, ra: float, dec: float) -> str:
        """Build the IRSA ZTF light curve API URL."""
        return (
            f"{self.api_base_url}"
            f"?POS=CIRCLE+{ra:.7f}+{dec:.7f}+{self.search_radius_deg}"
            f"&BAD_CATFLAGS_MASK={self.bad_catflags_mask}"
            f"&FORMAT=CSV"
        )

    def cache_path(self, source_id: str) -> Path:
        """Return the local cache file path for a Gaia source_id."""
        return self.cache_dir / f"{source_id}.csv"

    def _fetch_one(
        self,
        source_id: str,
        ra: float,
        dec: float,
        stop_event: threading.Event,
    ) -> tuple[str, str]:
        """Download a single star's light curve with adaptive retries and atomic caching."""
        if stop_event.is_set():
            return source_id, "deadline"

        dest = self.cache_path(source_id)
        if dest.exists() and not self.force_refresh:
            return source_id, "cached"

        url = self.build_url(ra, dec)
        session = self._get_session()

        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            if stop_event.is_set():
                return source_id, "deadline"
            try:
                self._rate_limiter.wait()
                resp = session.get(url, timeout=self.request_timeout_sec)

                if resp.status_code in RETRYABLE_STATUS_CODES:
                    self._rate_limiter.penalize()
                    raise requests.HTTPError(
                        f"Retryable HTTP {resp.status_code}", response=resp
                    )
                resp.raise_for_status()

                text = resp.text
                stripped = text.lstrip().lower()
                if stripped.startswith("<!doctype html") or stripped.startswith("<html"):
                    self._rate_limiter.penalize()
                    raise requests.RequestException("IRSA returned HTML error page instead of CSV")

                tmp_path = dest.with_suffix(".csv.tmp")
                tmp_path.write_text(text, encoding="utf-8")
                os.replace(tmp_path, dest)
                self._rate_limiter.reward()

                non_empty_lines = [line for line in text.splitlines() if line.strip()]
                if len(non_empty_lines) <= 1:
                    return source_id, "empty"
                return source_id, "downloaded"

            except (requests.RequestException, OSError) as exc:
                last_err = exc
                if attempt + 1 < self.max_retries and not stop_event.is_set():
                    delay = min(self.backoff_max_sec, self.backoff_base_sec * (2**attempt))
                    delay += random.uniform(0.0, 0.5)
                    logger.warning(
                        "Source %s attempt %d/%d failed (%s). Retrying in %.2fs...",
                        source_id,
                        attempt + 1,
                        self.max_retries,
                        exc,
                        delay,
                    )
                    time.sleep(delay)

        logger.error("Failed to fetch ZTF light curve for source %s: %s", source_id, last_err)
        return source_id, "failed"

    def fetch_all(
        self,
        candidates_df: pd.DataFrame,
        deadline_monotonic: float | None = None,
    ) -> FetchStats:
        """Fetch ZTF light curves concurrently, skipping cached files upfront and honoring deadline."""
        stats = FetchStats(total_requested=len(candidates_df))
        if candidates_df.empty:
            return stats

        # Pre-filter cached files in O(N) before spawning worker tasks
        existing = {p.stem for p in self.cache_dir.glob("*.csv")} if not self.force_refresh else set()
        pending: list[tuple[str, float, float]] = []
        for row in candidates_df.itertuples(index=False):
            sid = str(row.source_id)
            if sid in existing:
                stats.cached += 1
            else:
                pending.append((sid, float(row.ra), float(row.dec)))

        if not pending:
            logger.info("All %d stars already cached locally in %s.", stats.cached, self.cache_dir)
            return stats

        logger.info(
            "Fetching %d uncached ZTF light curves (%d already cached, max_workers=%d)",
            len(pending),
            stats.cached,
            self.max_workers,
        )

        stop_event = threading.Event()
        # Submit in bounded batches so deadline cutoff is clean and responsive
        batch_size = max(self.max_workers * 8, 40)

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor, tqdm(
            total=len(pending),
            desc="Fetching ZTF light curves",
            unit="star",
        ) as pbar:
            for start in range(0, len(pending), batch_size):
                if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                    stop_event.set()
                    stats.skipped_deadline += len(pending) - start
                    logger.info(
                        "Time budget reached; stopping fetch cleanly (%d stars deferred for next run).",
                        stats.skipped_deadline,
                    )
                    break

                batch = pending[start : start + batch_size]
                futures = {
                    executor.submit(self._fetch_one, sid, ra, dec, stop_event): sid
                    for sid, ra, dec in batch
                }
                for future in as_completed(futures):
                    if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                        stop_event.set()
                    sid, status = future.result()
                    if status == "downloaded":
                        stats.downloaded += 1
                    elif status == "cached":
                        stats.cached += 1
                    elif status == "empty":
                        stats.empty += 1
                    elif status == "deadline":
                        stats.skipped_deadline += 1
                    else:
                        stats.failed += 1
                        stats.failed_source_ids.append(sid)
                    pbar.update(1)

        logger.info(
            "ZTF fetch complete: downloaded=%d, cached=%d, empty=%d, failed=%d, deferred=%d",
            stats.downloaded,
            stats.cached,
            stats.empty,
            stats.failed,
            stats.skipped_deadline,
        )
        return stats
