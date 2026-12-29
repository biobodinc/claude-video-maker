/**
 * Playwright helper: one JSON request in, one JSON reply out.
 *   node browser.cjs '{"task":"check"}'
 *   node browser.cjs '{"task":"shot","url":"…","out":"frame.png","width":1280,"height":720,"steps":[…]}'
 * Steps run in order: {"click":"#id"} {"press":"Space"} {"wait":"css"} {"until":"js"} {"run":"js"} {"pause":300}
 */
const path = require("path");
const fs = require("fs");
const { execFileSync } = require("child_process");

/** This project's Playwright first, then one the person already installed globally. */
function playwrightFolder(toolsFolder) {
  const places = [toolsFolder && path.join(toolsFolder, "node_modules"), process.cwd()].filter(Boolean);
  try {
    return path.dirname(require.resolve("playwright/package.json", { paths: places }));
  } catch {
    const npm = process.platform === "win32" ? "npm.cmd" : "npm";
    const globalFolder = execFileSync(npm, ["root", "-g"], { shell: process.platform === "win32" }).toString().trim();
    return path.join(globalFolder, "playwright");
  }
}

/** Playwright keeps a small headless-only build beside its full browser; HyperFrames renders faster with it on Linux. */
function headlessShell(fullBrowser) {
  const folder = path.dirname(fullBrowser.split(/[\\/]chromium-\d+[\\/]/)[0] + "/x");
  if (!fs.existsSync(folder)) return "";
  for (const name of fs.readdirSync(folder).filter((n) => /^chromium_headless_shell-\d+$/.test(n)).sort().reverse()) {
    for (const build of fs.readdirSync(path.join(folder, name))) {
      const file = path.join(folder, name, build, process.platform === "win32" ? "chrome-headless-shell.exe" : "chrome-headless-shell");
      if (fs.existsSync(file)) return file;
    }
  }
  return "";
}

async function walk(page, steps) {
  for (const step of steps || []) {
    if (step.click) await page.click(step.click);
    if (step.press) await page.keyboard.press(step.press);
    if (step.wait) await page.waitForSelector(step.wait, { timeout: step.timeout || 20000 });
    if (step.until) await page.waitForFunction(step.until, null, { timeout: step.timeout || 20000 });
    if (step.run) await page.evaluate(step.run);
    if (step.pause) await page.waitForTimeout(step.pause);
  }
}

async function main(request) {
  const folder = playwrightFolder(request.tools);
  const { chromium } = require(folder);
  const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
  try {
    const page = await browser.newPage({
      viewport: { width: request.width || 1280, height: request.height || 720 },
      deviceScaleFactor: request.scale || 1,
    });
    if (request.task === "check") {
      await page.setContent("<h1>ready</h1>");
      const picture = await page.screenshot();
      const h264 = await page.evaluate(() => document.createElement("video").canPlayType('video/mp4; codecs="avc1.640028"'));
      const { version } = require(path.join(folder, "package.json"));
      return { version, browser: browser.version(), picture: picture.length, h264, shell: headlessShell(chromium.executablePath()) };
    }
    const errors = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
    await page.goto(request.url, { waitUntil: "load" });
    await walk(page, request.steps);
    await page.screenshot({ path: request.out, fullPage: Boolean(request.fullPage) });
    return { out: request.out, errors, value: request.read ? await page.evaluate(request.read) : null };
  } finally {
    await browser.close();
  }
}

main(JSON.parse(process.argv[2])).then(
  (reply) => console.log(JSON.stringify(reply)),
  (error) => {
    console.error(String((error && error.message) || error));
    process.exit(1);
  },
);
