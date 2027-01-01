const fs = require('node:fs');
const http = require('node:http');
const https = require('node:https');
const os = require('node:os');
const path = require('node:path');
const { execFileSync, spawn } = require('node:child_process');
const { findPythonExecutable } = require('../server/run_python');

const root = path.resolve(__dirname, '..');

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function resolveBackendConfig(env = process.env) {
  const zenithHome = env.ZENITH_HOME ? path.resolve(env.ZENITH_HOME) : path.join(os.homedir(), '.zenith');

  let parsedUrl = null;
  if (env.ZENITH_BACKEND_URL) {
    try {
      parsedUrl = new URL(env.ZENITH_BACKEND_URL);
    } catch {
      throw new Error(`Invalid ZENITH_BACKEND_URL: ${env.ZENITH_BACKEND_URL}`);
    }
  }

  const host = env.ZENITH_HOST || parsedUrl?.hostname || '127.0.0.1';
  const rawPort = env.ZENITH_PORT || parsedUrl?.port || (parsedUrl?.protocol === 'https:' ? '443' : '8765');
  const port = Number(rawPort);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`Invalid backend port: ${rawPort}`);
  }

  const connectHost = host === '0.0.0.0' || host === '::' || host === '[::]' ? '127.0.0.1' : host;
  const protocol = parsedUrl?.protocol === 'https:' ? 'https:' : 'http:';
  const baseUrl = `${protocol}//${connectHost}:${port}`;

  return {
    zenithHome,
    pidFile: path.join(zenithHome, 'backend.pid'),
    logFile: path.join(zenithHome, 'backend.log'),
    host,
    connectHost,
    port,
    backendUrl: env.ZENITH_BACKEND_URL || baseUrl,
    healthUrl: `${baseUrl}/health`,
  };
}

function isProcessAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    return Boolean(err && err.code === 'EPERM');
  }
}

function getProcessCommand(pid) {
  try {
    if (process.platform === 'win32') {
      return execFileSync(
        'powershell',
        ['-NoProfile', '-Command', `(Get-CimInstance Win32_Process -Filter "ProcessId=${pid}").CommandLine`],
        { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'], timeout: 3000 },
      ).trim();
    }
    return execFileSync('ps', ['-p', String(pid), '-o', 'command='], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
      timeout: 3000,
    }).trim();
  } catch {
    return '';
  }
}

function isZenithBackendCommand(command) {
  if (!command) return false;
  return (
    /server\.main\b/i.test(command) ||
    /\bzenith\b.*\bserve\b/i.test(command) ||
    /\buvicorn\b.*server\.api\.server/i.test(command)
  );
}

function findListeningPids(port) {
  try {
    if (process.platform === 'win32') {
      const output = execFileSync('netstat', ['-ano', '-p', 'TCP'], {
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'ignore'],
        timeout: 3000,
      });
      const pids = new Set();
      for (const line of output.split(/\r?\n/)) {
        const parts = line.trim().split(/\s+/);
        if (parts.length < 5) continue;
        const localAddr = parts[1];
        const state = parts[3];
        const pid = Number.parseInt(parts[4], 10);
        if (state === 'LISTENING' && localAddr.endsWith(`:${port}`) && Number.isInteger(pid) && pid > 0) {
          pids.add(pid);
        }
      }
      return Array.from(pids);
    }

    const output = execFileSync('lsof', ['-nP', `-iTCP:${port}`, '-sTCP:LISTEN', '-t'], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
      timeout: 3000,
    });
    const pids = new Set();
    for (const line of output.split(/\r?\n/)) {
      const pid = Number.parseInt(line.trim(), 10);
      if (Number.isInteger(pid) && pid > 0) {
        pids.add(pid);
      }
    }
    return Array.from(pids);
  } catch {
    return [];
  }
}

function probeHealth(healthUrl, timeoutMs = 1000) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (result) => {
      if (settled) return;
      settled = true;
      resolve(result);
    };

    try {
      const url = new URL(healthUrl);
      const client = url.protocol === 'https:' ? https : http;
      const req = client.get(url, { timeout: timeoutMs }, (res) => {
        let body = '';
        res.setEncoding('utf8');
        res.on('data', (chunk) => {
          body += chunk;
        });
        res.on('end', () => {
          try {
            const data = JSON.parse(body);
            done({
              reachable: true,
              statusCode: res.statusCode || 0,
              data,
            });
          } catch {
            done({
              reachable: true,
              statusCode: res.statusCode || 0,
              data: null,
            });
          }
        });
      });
      req.on('timeout', () => {
        req.destroy();
        done({ reachable: false, statusCode: 0, data: null });
      });
      req.on('error', () => {
        done({ reachable: false, statusCode: 0, data: null });
      });
    } catch {
      done({ reachable: false, statusCode: 0, data: null });
    }
  });
}

async function terminateProcess(pid, timeoutMs = 5000) {
  if (!isProcessAlive(pid)) return;

  if (process.platform === 'win32') {
    try {
      execFileSync('taskkill', ['/PID', String(pid), '/T', '/F'], {
        stdio: 'ignore',
        timeout: 5000,
      });
    } catch {
      try {
        process.kill(pid, 'SIGKILL');
      } catch {}
    }
    const deadline = Date.now() + timeoutMs;
    while (isProcessAlive(pid) && Date.now() < deadline) {
      await sleep(100);
    }
    return;
  }

  try {
    process.kill(pid, 'SIGTERM');
  } catch (err) {
    if (err && err.code === 'ESRCH') return;
    throw err;
  }

  const deadline = Date.now() + timeoutMs;
  while (isProcessAlive(pid) && Date.now() < deadline) {
    await sleep(100);
  }

  if (isProcessAlive(pid)) {
    try {
      process.kill(pid, 'SIGKILL');
    } catch (err) {
      if (err && err.code === 'ESRCH') return;
      throw err;
    }
    const killDeadline = Date.now() + 2000;
    while (isProcessAlive(pid) && Date.now() < killDeadline) {
      await sleep(50);
    }
  }
}

async function waitForPortFree(port, timeoutMs = 5000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (findListeningPids(port).length === 0) {
      return true;
    }
    await sleep(100);
  }
  return findListeningPids(port).length === 0;
}

async function stopExistingBackend(config) {
  const stoppedPids = new Set();

  if (fs.existsSync(config.pidFile)) {
    const raw = fs.readFileSync(config.pidFile, 'utf8').trim();
    const pid = Number.parseInt(raw, 10);
    if (Number.isInteger(pid) && pid > 0 && pid !== process.pid && isProcessAlive(pid)) {
      const command = getProcessCommand(pid);
      if (!command || isZenithBackendCommand(command)) {
        await terminateProcess(pid);
        stoppedPids.add(pid);
      }
    }
    fs.rmSync(config.pidFile, { force: true });
  }

  const listeningPids = findListeningPids(config.port).filter((pid) => pid !== process.pid && !stoppedPids.has(pid));

  if (listeningPids.length > 0) {
    const health = await probeHealth(config.healthUrl, 1000);
    const looksLikeZenithHealth = Boolean(
      health.reachable &&
        health.data &&
        typeof health.data === 'object' &&
        'handler' in health.data &&
        'storage' in health.data,
    );

    for (const pid of listeningPids) {
      const command = getProcessCommand(pid);
      if (isZenithBackendCommand(command) || looksLikeZenithHealth) {
        await terminateProcess(pid);
        stoppedPids.add(pid);
      } else {
        throw new Error(
          `Port ${config.port} is already in use by another process (PID ${pid}${command ? `: ${command}` : ''}).`,
        );
      }
    }
  }

  if (stoppedPids.size > 0) {
    const freed = await waitForPortFree(config.port, 5000);
    if (!freed) {
      throw new Error(`Timed out waiting for port ${config.port} to be released.`);
    }
  }

  return Array.from(stoppedPids);
}

function readLogTail(logFile, maxLines = 30) {
  try {
    const text = fs.readFileSync(logFile, 'utf8');
    const lines = text.trimEnd().split(/\r?\n/);
    return lines.slice(-maxLines).join('\n');
  } catch {
    return '';
  }
}

async function startDetachedBackend(config, env = process.env, readyTimeoutMs = 20000) {
  const selected = findPythonExecutable(true);
  if (!selected) {
    throw new Error(
      'Unable to find a usable Python interpreter. Activate or create the project virtualenv, or set ZENITH_PYTHON.',
    );
  }

  fs.mkdirSync(config.zenithHome, { recursive: true });
  const logFd = fs.openSync(config.logFile, 'a');

  const backendEnv = {
    ...env,
    ZENITH_HOST: config.host,
    ZENITH_PORT: String(config.port),
    ZENITH_HOME: config.zenithHome,
  };

  let child;
  try {
    child = spawn(selected.executable, [...selected.prefix, '-m', 'server.main', 'serve'], {
      cwd: root,
      env: backendEnv,
      detached: true,
      stdio: ['ignore', logFd, logFd],
      windowsHide: true,
    });
  } finally {
    fs.closeSync(logFd);
  }

  if (!child.pid) {
    throw new Error('Failed to spawn detached backend process.');
  }

  let exited = false;
  let exitCode = null;
  let exitSignal = null;
  child.once('exit', (code, signal) => {
    exited = true;
    exitCode = code;
    exitSignal = signal;
  });

  fs.writeFileSync(config.pidFile, `${child.pid}\n`, 'utf8');
  child.unref();

  const deadline = Date.now() + readyTimeoutMs;
  while (Date.now() < deadline) {
    if (exited || !isProcessAlive(child.pid)) {
      fs.rmSync(config.pidFile, { force: true });
      const tail = readLogTail(config.logFile);
      throw new Error(
        `Detached backend exited early (code=${exitCode}, signal=${exitSignal}).` +
          (tail ? `\n--- ${config.logFile} ---\n${tail}` : ''),
      );
    }

    const health = await probeHealth(config.healthUrl, 500);
    if (
      health.reachable &&
      health.statusCode === 200 &&
      health.data &&
      health.data.status === 'ok' &&
      health.data.handler === true
    ) {
      return child.pid;
    }

    await sleep(150);
  }

  const tail = readLogTail(config.logFile);
  throw new Error(
    `Timed out waiting for detached backend at ${config.healthUrl}.` +
      (tail ? `\n--- ${config.logFile} ---\n${tail}` : ''),
  );
}

function resolveFrontendLaunch() {
  const candidates = [
    path.join(root, 'node_modules', 'tsx', 'dist', 'cli.mjs'),
    path.join(root, 'tui', 'node_modules', 'tsx', 'dist', 'cli.mjs'),
  ];
  const tsxCli = candidates.find((candidate) => fs.existsSync(candidate));
  if (tsxCli) {
    return {
      command: process.execPath,
      args: [tsxCli, 'src/index.tsx'],
      cwd: path.join(root, 'tui'),
      shell: false,
    };
  }
  return {
    command: process.platform === 'win32' ? 'npm.cmd' : 'npm',
    args: ['run', 'dev', '--workspace', 'tui'],
    cwd: root,
    shell: process.platform === 'win32',
  };
}

function startFrontend(config, env = process.env) {
  const launch = resolveFrontendLaunch();
  const frontendEnv = {
    ...env,
    ZENITH_BACKEND_URL: config.backendUrl,
  };

  return new Promise((resolve, reject) => {
    const child = spawn(launch.command, launch.args, {
      cwd: launch.cwd,
      env: frontendEnv,
      stdio: 'inherit',
      shell: launch.shell,
    });

    const forwardSigint = () => {
      try {
        child.kill('SIGINT');
      } catch {}
    };
    const forwardSigterm = () => {
      try {
        child.kill('SIGTERM');
      } catch {}
    };

    process.on('SIGINT', forwardSigint);
    process.on('SIGTERM', forwardSigterm);

    const cleanup = () => {
      process.off('SIGINT', forwardSigint);
      process.off('SIGTERM', forwardSigterm);
    };

    child.once('error', (err) => {
      cleanup();
      reject(err);
    });
    child.once('exit', (code, signal) => {
      cleanup();
      if (typeof code === 'number') {
        resolve(code);
      } else {
        resolve(signal ? 1 : 0);
      }
    });
  });
}

async function main() {
  const config = resolveBackendConfig(process.env);
  const stoppedPids = await stopExistingBackend(config);
  if (stoppedPids.length > 0) {
    process.stdout.write(`[zenith] Stopped previous backend (PID ${stoppedPids.join(', ')})\n`);
  }

  const pid = await startDetachedBackend(config, process.env);
  process.stdout.write(`[zenith] Backend running in background (PID ${pid}, log: ${config.logFile})\n`);

  const exitCode = await startFrontend(config, process.env);
  process.exit(exitCode);
}

if (require.main === module) {
  main().catch((err) => {
    process.stderr.write(`[zenith] ${err instanceof Error ? err.message : String(err)}\n`);
    process.exit(1);
  });
}

module.exports = {
  findListeningPids,
  isProcessAlive,
  isZenithBackendCommand,
  probeHealth,
  resolveBackendConfig,
  resolveFrontendLaunch,
  startDetachedBackend,
  stopExistingBackend,
  terminateProcess,
};
