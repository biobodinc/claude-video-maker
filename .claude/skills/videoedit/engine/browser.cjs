/**
 * Playwright helper: one JSON request on stdin, one JSON reply on stdout.
 *   {"task":"check"}
 *   {"task":"shot","url":"…","out":"frame.png","width":1280,"height":720,"steps":[…]}   and "clear":true to leave out the page's own white
 *   {"task":"stills","scale":0.5,"pages":[{"url":"file:///…","timeline":"b1-long","at":1.2,"width":1920,"height":1080,"out":"b1.jpg"}]}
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

/** Draw many scenes at one moment each, a few pages at a time. */
async function stills(browser, { pages, scale, together = 4 }) {
  const waiting = [...pages], problems = [], notes = {};
  const draw = async () => {
    for (let job = waiting.shift(); job && !problems.length; job = waiting.shift()) {
      const page = await browser.newPage({ viewport: { width: job.width, height: job.height }, deviceScaleFactor: scale || 1 });
      page.on("pageerror", (error) => problems.push(`${job.timeline}: ${error.message}`));
      try {
        const timeout = 90000;                                       // a page of one's own may set up a whole 3D scene first, with three more doing the same
        await page.goto(job.url, { waitUntil: "load", timeout });
        await page.waitForFunction((name) => Boolean(window.__timelines?.[name]), job.timeline, { timeout });      // a timeline has then(), so never return it
        await page.evaluate(async ({ name, at }) => {
          window.__timelines[name].seek(at);
          await Promise.all([...document.images].map((image) => image.decode()));
        }, { name: job.timeline, at: job.at });
        await page.screenshot({ path: job.out, type: "jpeg", quality: 88 });
        notes[job.timeline] = await page.evaluate(() => window.__notes || []);
      } catch (error) {
        problems.push(`${job.timeline}: ${String(error.message).split("\n")[0]}`);
      } finally {
        await page.close();
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(together, pages.length) }, draw));
  if (problems.length) throw new Error(problems.join("\n"));
  return { drawn: pages.length, notes };
}

async function main(request) {
  const folder = playwrightFolder(request.tools);
  const { chromium } = require(folder);
  const browser = await chromium.launch({ args: ["--autoplay-policy=no-user-gesture-required"] });
  try {
    if (request.task === "stills") return await stills(browser, request);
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
    await page.screenshot({ path: request.out, fullPage: Boolean(request.fullPage), omitBackground: Boolean(request.clear), ...(/\.jpe?g$/.test(request.out) ? { type: "jpeg", quality: 88 } : {}) });
    return { out: request.out, errors, value: request.read ? await page.evaluate(request.read) : null };
  } finally {
    await browser.close();
  }
}

main(JSON.parse(fs.readFileSync(0, "utf8"))).then(
  (reply) => console.log(JSON.stringify(reply)),
  (error) => {
    console.error(String((error && error.message) || error));
    process.exit(1);
  },
);
