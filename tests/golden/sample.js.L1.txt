const fs = require("fs");

function readConfig(file) {
  const raw = fs.readFileSync(file, "utf8");
  const parsed = JSON.parse(raw);
  return parsed;
}

const helper = (x) => x + 1;

module.exports = { readConfig, helper };