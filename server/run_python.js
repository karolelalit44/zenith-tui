const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const root = path.resolve(__dirname, '..');
const args = process.argv.slice(2);

const candidates = [];
if (process.env.ZENITH_PYTHON) {
  candidates.push({ executable: process.env.ZENITH_PYTHON, prefix: [] });
}
candidates.push({
  executable: path.join(root, '.venv', 'Scripts', 'python.exe'),
  prefix: [],
});
candidates.push({
  executable: path.join(root, '.venv', 'bin', 'python'),
  prefix: [],
});
candidates.push({ executable: 'python3', prefix: [] });
candidates.push({ executable: 'python', prefix: [] });
candidates.push({ executable: 'py', prefix: ['-3'] });

function findPythonExecutable(requiresServerDeps) {
  const probeImport = requiresServerDeps
    ? 'import json_repair, sys; print(sys.version_info[0])'
    : 'import sys; print(sys.version_info[0])';

  function executableIsUsable(candidate) {
    if (candidate.executable.includes(path.sep) && !fs.existsSync(candidate.executable)) {
      return false;
    }
    const probe = spawnSync(
      candidate.executable,
      [...candidate.prefix, '-c', probeImport],
      { cwd: root, encoding: 'utf8', stdio: 'pipe' },
    );
    return probe.status === 0;
  }

  return candidates.find(executableIsUsable) || null;
}

function main() {
  const requiresServerDeps =
    args.length >= 2 && args[0] === '-m' && args[1] === 'server.main';
  const selected = findPythonExecutable(requiresServerDeps);
  if (!selected) {
    process.stderr.write(
      'Unable to find a usable Python interpreter.\n' +
        'Activate or create the project virtualenv, or set ZENITH_PYTHON.\n',
    );
    process.exit(127);
  }

  const launched = spawnSync(
    selected.executable,
    [...selected.prefix, ...args],
    { cwd: root, env: process.env, stdio: 'inherit' },
  );
  if (launched.error) {
    process.stderr.write(`${launched.error.message}\n`);
    process.exit(127);
  }
  process.exit(launched.status ?? 1);
}

if (require.main === module) {
  main();
}

module.exports = { findPythonExecutable };
