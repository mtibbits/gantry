// Print worksite pages to PDF in Chrome and measure each figure's print scale (#208).
//
//   node tools/print_pages.mjs --chrome PATH --out DIR [--state REQ] [--pin KEY] [--dark] [--no-script] PAGE.html...
//
// Starts its own headless Chrome over the DevTools protocol (Node >= 22: global
// fetch and WebSocket, no npm dependency), loads each page, and prints it on
// letter paper with 0.4 in margins and background graphics off, as Chrome's
// dialog does at its defaults, in portrait and in landscape:
// DIR/<stem>-<variant>-<orientation>.pdf. The variant is `plain`, or the flags
// given joined by `-` in the order state, pin, dark, noscript.
//
// --state REQ  first shows every leaf as a box, selects requirement REQ and
//              expands the schedule's first epic, by real mouse presses;
// --pin KEY    pins the leaf KEY by pressing its network box;
// --dark       emulates prefers-color-scheme: dark, on every emulation call;
// --no-script  loads the page with scripts off (the schedule stays empty).
//
// Each figure (`.plate > svg`: network or schedule) is measured at the paper's
// layout width with print media emulated and scrollbars hidden. Rows are
// appended to DIR/print-summary.tsv: its width and height attributes, the
// rendered width, the scale, and the smallest text before and after scaling.
//
// Exit 0 done; 1 a page or Chrome failed; 2 a usage error or no Chrome at PATH.
// docs/worksite-page.md#printing states the rules.

import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

const USAGE =
  "usage: node tools/print_pages.mjs --chrome PATH --out DIR [--state REQ] [--pin KEY] [--dark] [--no-script] PAGE.html...";
const HEADER = ["page", "variant", "orientation", "pdf_pages", "figure", "width_px", "height_px", "rendered_px",
  "scale_pct", "min_text_px", "min_text_pt"];
const PAPER = { width: 8.5, height: 11 };
const MARGIN = 0.4;
const WAIT_MS = 15000;

class Fail extends Error {
  constructor(message, code = 1) {
    super(message);
    this.code = code;
  }
}

function parseArgs(argv) {
  const opts = { pages: [], dark: false, noScript: false };
  const takes = { "--chrome": "chrome", "--out": "out", "--state": "state", "--pin": "pin" };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg in takes) {
      if (i + 1 >= argv.length) throw new Fail(USAGE, 2);
      opts[takes[arg]] = argv[++i];
    } else if (arg === "--dark") opts.dark = true;
    else if (arg === "--no-script") opts.noScript = true;
    else if (arg.startsWith("--")) throw new Fail(USAGE, 2);
    else opts.pages.push(arg);
  }
  if (!opts.chrome || !opts.out || opts.pages.length === 0) throw new Fail(USAGE, 2);
  if (opts.noScript && (opts.state !== undefined || opts.pin !== undefined)) throw new Fail(USAGE, 2);
  return opts;
}

function variantOf(opts) {
  const parts = [];
  if (opts.state !== undefined) parts.push("state");
  if (opts.pin !== undefined) parts.push("pin");
  if (opts.dark) parts.push("dark");
  if (opts.noScript) parts.push("noscript");
  return parts.length ? parts.join("-") : "plain";
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// One WebSocket to the browser target; pages are reached through flattened sessions.
class Cdp {
  constructor(ws) {
    this.ws = ws;
    this.next = 1;
    this.pending = new Map();
    this.listeners = [];
    ws.addEventListener("close", () => {
      for (const waiter of this.pending.values()) {
        waiter.reject(new Fail(`${waiter.method}: chrome closed the DevTools connection`));
      }
      this.pending.clear();
    });
    ws.addEventListener("message", (event) => {
      const msg = JSON.parse(event.data);
      if (msg.id !== undefined) {
        const waiter = this.pending.get(msg.id);
        if (!waiter) return;
        this.pending.delete(msg.id);
        if (msg.error) waiter.reject(new Fail(`${waiter.method}: ${msg.error.message}`));
        else waiter.resolve(msg.result);
      } else {
        for (const listener of [...this.listeners]) listener(msg);
      }
    });
  }

  send(method, params = {}, sessionId = undefined) {
    const id = this.next++;
    const message = { id, method, params };
    if (sessionId) message.sessionId = sessionId;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, method });
      this.ws.send(JSON.stringify(message));
    });
  }

  once(method, sessionId, timeoutMs) {
    return new Promise((resolve, reject) => {
      const listener = (msg) => {
        if (msg.method === method && msg.sessionId === sessionId) {
          this.listeners = this.listeners.filter((l) => l !== listener);
          clearTimeout(timer);
          resolve(msg.params);
        }
      };
      const timer = setTimeout(() => {
        this.listeners = this.listeners.filter((l) => l !== listener);
        reject(new Fail(`timeout waiting for ${method}`));
      }, timeoutMs);
      this.listeners.push(listener);
    });
  }
}

async function launch(chrome, profile) {
  const portFile = path.join(profile, "DevToolsActivePort");
  fs.rmSync(portFile, { force: true });
  const child = spawn(chrome, ["--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
    "--remote-debugging-port=0", `--user-data-dir=${profile}`, "about:blank"], { stdio: "ignore" });
  const exited = new Promise((resolve) => child.once("exit", resolve));
  child.once("error", () => {});
  const deadline = Date.now() + WAIT_MS;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) break;
    let text = "";
    try {
      text = fs.readFileSync(portFile, "utf8");
    } catch {}
    const [port, wsPath] = text.split(/\r?\n/);
    if (port && wsPath) {
      const ws = new WebSocket(`ws://127.0.0.1:${port.trim()}${wsPath.trim()}`);
      try {
        await new Promise((resolve, reject) => {
          ws.addEventListener("open", resolve, { once: true });
          ws.addEventListener("error", () => reject(new Fail("cannot connect to chrome's DevTools port")), { once: true });
        });
      } catch (err) {
        child.kill(); // only the child this tool started, by its handle
        await Promise.race([exited, sleep(5000)]);
        throw err;
      }
      return { child, exited, cdp: new Cdp(ws) };
    }
    await sleep(100);
  }
  return { child, exited, cdp: null };
}

async function shutdown(browser, profile) {
  if (browser) {
    if (browser.cdp) {
      try {
        await Promise.race([browser.cdp.send("Browser.close"), sleep(5000)]);
      } catch {
        // The browser may close the socket before it answers.
      }
    }
    if (browser.child.exitCode === null && browser.child.signalCode === null) {
      const gone = await Promise.race([browser.exited.then(() => true), sleep(5000).then(() => false)]);
      if (!gone) {
        browser.child.kill(); // only the child this tool started, by its handle
        await Promise.race([browser.exited, sleep(5000)]);
      }
    }
  }
  try {
    fs.rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  } catch (err) {
    // A failed removal must not hide the error that ended the run.
    process.stderr.write(`print_pages: could not remove ${profile}: ${err.message}\n`);
  }
}

async function evaluate(cdp, sessionId, expression) {
  const { result, exceptionDetails } = await cdp.send("Runtime.evaluate",
    { expression, awaitPromise: true, returnByValue: true }, sessionId);
  if (exceptionDetails) throw new Fail(`page script failed: ${exceptionDetails.text}`);
  return result.value;
}

// Runs fn in the page with args passed as values, so a value from the command line is never
// pasted into script source.
async function call(cdp, sessionId, fn, ...args) {
  const { result: page } = await cdp.send("Runtime.evaluate", { expression: "globalThis" }, sessionId);
  const { result, exceptionDetails } = await cdp.send("Runtime.callFunctionOn", {
    functionDeclaration: fn.toString(), objectId: page.objectId, arguments: args.map((value) => ({ value })),
    awaitPromise: true, returnByValue: true,
  }, sessionId);
  if (exceptionDetails) throw new Fail(`page script failed: ${exceptionDetails.text}`);
  return result.value;
}

async function centre(cdp, sessionId, selector, page) {
  const at = await call(cdp, sessionId, (sel) => {
    const el = document.querySelector(sel);
    if (!el) return null;
    el.scrollIntoView({ block: "center", inline: "center" });
    const r = el.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  }, selector);
  if (at === null) throw new Fail(`no element ${selector} on ${page}`);
  return at;
}

async function press(cdp, sessionId, selector, page) {
  const { x, y } = await centre(cdp, sessionId, selector, page);
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y }, sessionId);
  await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x, y, button: "left", clickCount: 1 }, sessionId);
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x, y, button: "left", clickCount: 1 }, sessionId);
}

async function moveAway(cdp, sessionId, page) {
  const { x, y } = await centre(cdp, sessionId, "h1", page);
  await cdp.send("Input.dispatchMouseEvent", { type: "mouseMoved", x, y }, sessionId);
}

async function until(deadline, probe) {
  while (Date.now() < deadline) {
    if (await probe()) return true;
    await sleep(100);
  }
  return false;
}

const MEASURE = `(() => [...document.querySelectorAll(".plate > svg")].flatMap((svg) => {
  const figure = svg.classList.contains("net") ? "network" : svg.classList.contains("gantt") ? "schedule" : null;
  if (figure === null) return [];
  const sizes = [...svg.querySelectorAll("text")].filter((t) => t.getClientRects().length > 0)
    .map((t) => parseFloat(getComputedStyle(t).fontSize));
  return [{ figure, width: Number(svg.getAttribute("width")), height: Number(svg.getAttribute("height")),
            rendered: svg.getBoundingClientRect().width, minText: sizes.length ? Math.min(...sizes) : null }];
}))()`;

function pdfPages(bytes) {
  return (bytes.toString("latin1").match(/\/Type\s*\/Page(?![a-zA-Z])/g) || []).length;
}

function appendRows(file, rows) {
  const fresh = !fs.existsSync(file) || fs.statSync(file).size === 0;
  const lines = (fresh ? [HEADER] : []).concat(rows).map((row) => row.join("\t") + "\n");
  fs.appendFileSync(file, lines.join(""));
}

async function printPage(cdp, opts, pagePath, variant) {
  const page = path.basename(pagePath);
  const stem = path.basename(pagePath, path.extname(pagePath));
  const features = opts.dark ? [{ name: "prefers-color-scheme", value: "dark" }] : [];
  const { targetId } = await cdp.send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await cdp.send("Target.attachToTarget", { targetId, flatten: true });
  try {
    await cdp.send("Page.enable", {}, sessionId);
    await cdp.send("Runtime.enable", {}, sessionId);
    if (opts.noScript) await cdp.send("Emulation.setScriptExecutionDisabled", { value: true }, sessionId);
    await cdp.send("Emulation.setEmulatedMedia", { media: "", features }, sessionId);
    const deadline = Date.now() + WAIT_MS;
    const loaded = cdp.once("Page.loadEventFired", sessionId, WAIT_MS);
    loaded.catch(() => {}); // handled below; a navigate failure must not leave it unhandled
    await cdp.send("Page.navigate", { url: pathToFileURL(path.resolve(pagePath)).href }, sessionId);
    const notReady = new Fail(`page not ready in 15 s: ${page}`);
    await loaded.catch(() => { throw notReady; });
    await evaluate(cdp, sessionId, "document.fonts.ready.then(() => true)");
    const drawn = () => evaluate(cdp, sessionId, "!!document.querySelector('#gantt svg')");
    if (!opts.noScript && !(await until(deadline, drawn))) {
      throw notReady;
    }
    if (opts.state !== undefined) {
      await press(cdp, sessionId, 'button[data-control="zoom"][data-value="all"]', page);
      const reqButton = `button[data-control="requirement"][data-value=${JSON.stringify(opts.state)}]`;
      await press(cdp, sessionId, reqButton, page);
      await press(cdp, sessionId, '#gantt .g-toggle[data-lane="0"]', page);
      await moveAway(cdp, sessionId, page);
      const check = () => call(cdp, sessionId, (button, req) => ({
        mode: document.querySelector(".net").classList.contains("mode-wave") ? "wave" : "all",
        req: document.querySelector(button).getAttribute("aria-pressed") === "true" ? req : null,
        leaves: [...document.querySelectorAll("#gantt .g-leaf")].filter((t) => t.getClientRects().length > 0).length,
      }), reqButton, opts.state);
      const ok = async () => {
        const s = await check();
        return s.mode === "all" && s.req !== null && s.leaves > 0;
      };
      if (!(await until(deadline, ok))) {
        throw new Fail(`state not reached on ${page}: ${JSON.stringify(await check())}`);
      }
      console.log(`state: ${JSON.stringify(await check())}`);
    }
    if (opts.pin !== undefined) {
      await press(cdp, sessionId, `.net .node[data-item=${JSON.stringify(opts.pin)}]`, page);
      await moveAway(cdp, sessionId, page);
      const pinned = () =>
        evaluate(cdp, sessionId, "document.querySelector('.sheet')?.classList.contains('pinned') === true");
      if (!(await until(deadline, pinned))) {
        throw new Fail(`state not reached on ${page}: {"pinned":false}`);
      }
    }
    for (const landscape of [false, true]) {
      const orientation = landscape ? "landscape" : "portrait";
      const paperWidth = landscape ? PAPER.height : PAPER.width;
      const paperHeight = landscape ? PAPER.width : PAPER.height;
      await cdp.send("Emulation.setEmulatedMedia", { media: "print", features }, sessionId);
      await cdp.send("Emulation.setScrollbarsHidden", { hidden: true }, sessionId);
      await cdp.send("Emulation.setDeviceMetricsOverride", {
        width: Math.floor((paperWidth - 2 * MARGIN) * 96), height: Math.floor((paperHeight - 2 * MARGIN) * 96),
        deviceScaleFactor: 1, mobile: false,
      }, sessionId);
      const figures = await evaluate(cdp, sessionId, MEASURE);
      await cdp.send("Emulation.clearDeviceMetricsOverride", {}, sessionId);
      await cdp.send("Emulation.setScrollbarsHidden", { hidden: false }, sessionId);
      await cdp.send("Emulation.setEmulatedMedia", { media: "", features }, sessionId);
      const dark = await evaluate(cdp, sessionId, "matchMedia('(prefers-color-scheme: dark)').matches");
      console.log(`emulation: ${variant} ${orientation} prefers-color-scheme=${dark ? "dark" : "light"}`);
      const { data } = await cdp.send("Page.printToPDF", {
        landscape, paperWidth: PAPER.width, paperHeight: PAPER.height,
        marginTop: MARGIN, marginBottom: MARGIN, marginLeft: MARGIN, marginRight: MARGIN, printBackground: false,
      }, sessionId);
      const bytes = Buffer.from(data, "base64");
      const name = `${stem}-${variant}-${orientation}.pdf`;
      fs.writeFileSync(path.join(opts.out, name), bytes);
      const pages = pdfPages(bytes);
      console.log(`wrote ${name} (${pages} pages)`);
      appendRows(path.join(opts.out, "print-summary.tsv"), figures.map((f) => {
        const scale = f.rendered / f.width;
        return [stem, variant, orientation, pages, f.figure, f.width, f.height, f.rendered.toFixed(1),
          (scale * 100).toFixed(1), f.minText ?? "", f.minText === null ? "" : (f.minText * scale * 0.75).toFixed(2)];
      }));
    }
  } finally {
    await cdp.send("Target.closeTarget", { targetId }).catch(() => {});
  }
}

async function main(argv) {
  const opts = parseArgs(argv);
  if (typeof WebSocket !== "function" || typeof fetch !== "function") {
    throw new Fail(`needs Node 22 or later (global WebSocket and fetch); this is Node ${process.versions.node}`, 2);
  }
  if (!fs.existsSync(opts.chrome) || !fs.statSync(opts.chrome).isFile()) {
    throw new Fail(`chrome not found: ${opts.chrome}`, 2);
  }
  fs.mkdirSync(opts.out, { recursive: true });
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "print-pages-"));
  let browser = null;
  try {
    browser = await launch(opts.chrome, profile);
    if (browser.cdp === null) throw new Fail("chrome gave no DevTools port in 15 s");
    const { product } = await browser.cdp.send("Browser.getVersion");
    console.log(`chrome: ${product}`);
    const variant = variantOf(opts);
    for (const page of opts.pages) await printPage(browser.cdp, opts, page, variant);
  } finally {
    await shutdown(browser, profile);
  }
}

main(process.argv.slice(2)).then(
  () => process.exit(0),
  (err) => {
    const fail = err instanceof Fail ? err : new Fail(err && err.message ? err.message : String(err));
    process.stderr.write((fail.message === USAGE ? USAGE : `print_pages: ${fail.message}`) + "\n");
    process.exit(fail.code);
  },
);
