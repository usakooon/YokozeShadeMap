const fs=require('node:fs'), assert=require('node:assert/strict');
const html=fs.readFileSync('docs/index.html','utf8');
const script=html.split('<script>').pop().split('</script>')[0];
new Function(script);
const ratio=new Function(script.slice(script.indexOf('function areaRatio'),script.indexOf('function statsForSelection'))+';return areaRatio')();
const data=require('./docs/data/areas.json'), summary=require('./docs/data/summary.json');
const test={types:['a','b'],keys:['x'],regions:[{groups:[[1,2,2,0],[2,1,1,0],[3,1,1,1]]}]};
assert.equal(ratio(test,0,new Set(['a','b']),'x').mean,25);
assert.equal(ratio(test,0,new Set(['b']),'x').mean,50);
assert.equal(ratio(test,0,new Set(['missing']),'x').mean,null);
for(const key of data.keys){
 for(const kinds of [[],...data.types.map(k=>[k]),['residential','track']]){
  const [all,a,b]=data.regions.map((_,i)=>ratio(data,i,new Set(kinds),key));
  assert.equal(all.valid,a.valid+b.valid);
  assert.equal(all.hits,a.hits+b.hits);
  if(!kinds.length){
   assert.ok(Math.abs(all.mean-summary.overall[key])<=.00501);
   console.log(key,all.mean,a.mean,b.mean);
  }
 }
}
