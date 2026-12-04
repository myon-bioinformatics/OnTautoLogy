// Build the public seed with the same definitions as the workboard.
// Browser-generated timestamps and private localStorage edits have no public source.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../site/third-design');
const records = fs.readFileSync(path.join(root, 'review-records.js'), 'utf8');
const evidence = JSON.parse(fs.readFileSync(path.join(root, 'baseline-evidence.json')));
const {protocol, ...board} = vm.runInNewContext(records + '\n({...fresh(), recordedHierarchy, protocol})', {
  evidence, now: () => undefined, structuredClone
});
if(board.reviewRevision !== 1 || !Array.isArray(board.criteria)) {
  throw Error('current workboard seed is missing the required review contract');
}
for (const run of board.runs) {
  if(run.signature !== protocol(board, run.scope)) {
    throw Error('frozen baseline signature does not match the current protocol: ' + run.id);
  }
}
console.log(JSON.stringify(board));
