const { chromium } = require("playwright");
const fs = require("node:fs");
const path = require("node:path");

(async () => {
  const out = path.join(process.cwd(), "artifacts", "preview-cam");
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ headless: true });
  const errors = [];
  const page = await browser.newPage({ viewport: { width: 1440, height: 1100 }, deviceScaleFactor: 1 });
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });

  await page.goto("http://127.0.0.1:8765/mapas-cam.html", { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => document.querySelector("#mapStatus")?.textContent.includes("9 / 9"), { timeout: 30000 });
  await page.waitForTimeout(1800);
  await page.screenshot({ path: path.join(out, "mapas-cam-escritorio.png"), fullPage: true });

  const desktop = await page.evaluate(() => ({
    title: document.title,
    mapStatus: document.querySelector("#mapStatus")?.textContent,
    markers: document.querySelectorAll(".leaflet-marker-icon").length,
    rows: document.querySelectorAll("#summaryRows tr").length,
    boundary: document.querySelectorAll(".leaflet-overlay-pane path").length,
    updated: document.querySelector("#updated")?.textContent
  }));

  await page.locator('[data-model="arome"]').click();
  await page.waitForTimeout(300);
  const arome = await page.evaluate(() => ({
    activeModel: document.querySelector("[data-model].active")?.dataset.model,
    horizon72Disabled: document.querySelector('[data-horizon="72"]')?.disabled,
    snowNoteVisible: !document.querySelector("#aromeNote")?.hidden,
    missingDataNoteVisible: !document.querySelector("#aromeDataNote")?.hidden,
    mapStatus: document.querySelector("#mapStatus")?.textContent
  }));
  await page.screenshot({ path: path.join(out, "mapas-cam-arome.png"), fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.reload({ waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => document.querySelector("#mapStatus")?.textContent.includes("9 / 9"), { timeout: 30000 });
  await page.waitForTimeout(1200);
  await page.screenshot({ path: path.join(out, "mapas-cam-movil.png"), fullPage: true });

  await browser.close();
  const report = { desktop, arome, pageErrors: errors };
  fs.writeFileSync(path.join(out, "resultado-preview.json"), JSON.stringify(report, null, 2));
  if (desktop.markers !== 9 || desktop.rows !== 9 || arome.activeModel !== "arome" ||
      !arome.horizon72Disabled || !arome.snowNoteVisible || errors.length) {
    console.error(JSON.stringify(report, null, 2));
    process.exit(1);
  }
  console.log(JSON.stringify(report, null, 2));
})().catch(error => { console.error(error); process.exit(1); });
