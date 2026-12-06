const { app, BrowserWindow, ipcMain, shell } = require("electron");
const path = require("path");
const { spawn } = require("child_process");
const http = require("http");

let mainWindow = null;
let apiProc = null;

function checkApiHealth() {
  return new Promise((resolve) => {
    const req = http.get("http://127.0.0.1:8765/api/health", (res) => {
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.setTimeout(1000, () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function ensureBackendRunning() {
  const alive = await checkApiHealth();
  if (alive) return;

  const projectRoot = path.resolve(__dirname, "..", "..");
  const pythonBin = path.join(projectRoot, "env", "bin", "python");

  apiProc = spawn(
    pythonBin,
    ["-m", "uvicorn", "api.server:app", "--host", "127.0.0.1", "--port", "8765"],
    {
      cwd: projectRoot,
      stdio: "inherit",
    }
  );
  apiProc.on("exit", () => {
    apiProc = null;
  });

  // Wait up to 20s for FastAPI to finish loading the Parquet dataset and bind port 8765
  for (let i = 0; i < 40; i++) {
    const ready = await checkApiHealth();
    if (ready) break;
    await new Promise((r) => setTimeout(r, 500));
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1540,
    height: 940,
    minWidth: 1180,
    minHeight: 720,
    backgroundColor: "#05060A",
    title: "ASTRAEA — Time-Domain Astrophysics Discovery Suite",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.setMenuBarVisibility(false);

  if (process.env.ELECTRON_DEV === "1") {
    mainWindow.loadURL("http://127.0.0.1:5173");
  } else {
    mainWindow.loadFile(path.join(__dirname, "..", "dist", "index.html"));
  }

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

ipcMain.handle("open-external", async (_event, url) => {
  if (typeof url === "string" && (url.startsWith("https://") || url.startsWith("http://"))) {
    await shell.openExternal(url);
  }
});

app.whenReady().then(async () => {
  await ensureBackendRunning();
  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (apiProc) {
    apiProc.kill();
    apiProc = null;
  }
  if (process.platform !== "darwin") {
    app.quit();
  }
});
