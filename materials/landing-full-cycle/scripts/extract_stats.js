// Агрегация статистики токенов и инструментов из transcript.jsonl.
// Запуск: node extract_stats.js <путь_к_transcript.jsonl>

const fs = require('fs');

const logPath = process.argv[2];
if (!logPath || !fs.existsSync(logPath)) {
  console.error('Usage: node extract_stats.js <path-to-transcript.jsonl>');
  process.exit(1);
}

const lines = fs.readFileSync(logPath, 'utf8').trim().split('\n').filter(Boolean);
const totals = { uncachedInput: 0, cacheRead: 0, output: 0, allInput: 0, grandTotal: 0, llmCalls: 0, toolCalls: 0 };
const byModel = {};
const byTool = {};

for (const line of lines) {
  const obj = JSON.parse(line);
  if (obj.input_tokens !== undefined || obj.output_tokens !== undefined || obj.cache_read_tokens !== undefined) {
    const inp = obj.input_tokens || 0;
    const cache = obj.cache_read_tokens || 0;
    const out = obj.output_tokens || 0;
    const tools = (obj.tool_calls || []).map(t => t.name);

    totals.uncachedInput += inp;
    totals.cacheRead += cache;
    totals.output += out;
    totals.allInput += inp + cache;
    totals.grandTotal += inp + cache + out;
    totals.llmCalls += 1;
    totals.toolCalls += tools.length;

    const m = obj.model || 'unknown';
    if (!byModel[m]) byModel[m] = { uncachedInput: 0, cacheRead: 0, output: 0, calls: 0 };
    byModel[m].uncachedInput += inp;
    byModel[m].cacheRead += cache;
    byModel[m].output += out;
    byModel[m].calls += 1;

    for (const t of tools) byTool[t] = (byTool[t] || 0) + 1;
  }
}

console.log(JSON.stringify({ totals, byModel, byTool }, null, 2));
