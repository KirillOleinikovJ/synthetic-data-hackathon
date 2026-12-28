// Local WASM runtime and local language data only.
const path = require("node:path")
const fs = require("node:fs")
const modules = path.join(__dirname, "..", "output", "ocr", "node_modules")
const {createWorker} = require(path.join(modules, "tesseract.js"))
const {langPath} = require(path.join(modules, "@tesseract.js-data/deu"))
async function run() {
  const worker = await createWorker("deu", 1, {langPath, cacheMethod:"none"})
  try {
    const {data} = await worker.recognize(fs.readFileSync(0))
    process.stdout.write(data.text)
  } finally { await worker.terminate() }
}
run().catch(e=>{ console.error(e.message); process.exitCode=1 })
