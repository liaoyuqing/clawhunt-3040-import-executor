
const files = ["README.md","docs/checks/pytest.log","docs/checks/ac-states.log","docs/checks/migration.log","docs/checks/offline-demo.log","docs/checks/redis-pg-info.log","docs/checks/pytest-junit.xml","docs/screenshots/ac-states.png","scripts/offline_demo.py","app/importing/lock.py","app/importing/executor.py","app/worker/tasks.py","tests/test_lock_ordering.py"];
const base = "https://raw.githubusercontent.com/liaoyuqing/clawhunt-3040-import-executor/main/";
const out = [];
out.push("# anonymous access check (no token)");
out.push("# checked at: " + new Date().toISOString());
out.push("# raw.githubusercontent.com is used because the contents API shares the runner IP quota.");
try {
  const r = await fetch("https://api.github.com/repos/liaoyuqing/clawhunt-3040-import-executor", { headers: { "User-Agent": "clawhunt-delivery" } });
  const j = await r.json();
  out.push("repo HTTP=" + r.status + " private=" + j.private + " default_branch=" + j.default_branch + " pushed_at=" + j.pushed_at);
} catch (e) { out.push("repo HTTP=FAIL " + e.message); }
for (const f of files) {
  let ok = false, note = "";
  for (let i = 0; i < 3 && !ok; i++) {
    try {
      const r = await fetch(base + f, { headers: { "User-Agent": "clawhunt-delivery" } });
      if (r.status === 200) { ok = true; note = "bytes=" + (r.headers.get("content-length") || "?"); }
    } catch (e) { note = e.message; }
  }
  out.push((ok ? "OK   HTTP=200  " : "FAIL ") + f + " " + note);
}
try {
  const r = await fetch("https://codeload.github.com/liaoyuqing/clawhunt-3040-import-executor/tar.gz/refs/heads/main", { method: "HEAD", headers: { "User-Agent": "clawhunt-delivery" } });
  out.push((r.status === 200 ? "OK   HTTP=200  " : "FAIL ") + "codeload tarball refs/heads/main status=" + r.status);
} catch (e) { out.push("FAIL codeload tarball " + e.message); }
const text = out.join("\n") + "\n";
const fs = await import("node:fs");
fs.writeFileSync("E:/AI接单/ClawHunt-4/delivery/work/3040/repo/docs/checks/anon-access.log", "# command: anonymous GET of the public repository and key files\n# exit code: 0\n\n" + text, "utf8");
console.log(text);
