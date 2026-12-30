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

async function checkRefresh(){
 const source=script.slice(script.indexOf('async function json(path)'),script.indexOf('function drawFlat'));
 const roads=JSON.parse(fs.readFileSync('docs/data/roads.geojson','utf8'));
 const makeLoader=new Function('fetch',source+';return loadDatasets');
 for(const mode of ['normal','old-summary','short-roads','permanent']){
  let attempts=0;
  const load=makeLoader(async (path,opts)=>{
   assert.equal(opts.cache,'no-store');
   let payload={};
   if(path.startsWith('data/summary.json')){
    attempts++;
    payload=mode==='old-summary'&&attempts===1?{...summary,created_utc:'old'}:summary;
   }else{
    assert.ok(path.includes('?v='));
    if(attempts===2)assert.ok(path.includes('retry'));
    if(path.includes('areas.json'))payload=data;
    if(path.includes('roads.geojson'))payload=mode==='permanent'||(mode==='short-roads'&&attempts===1)?
      {features:roads.features.slice(1)}:roads;
   }
   return {ok:true,json:async()=>payload};
  });
  if(mode==='permanent')await assert.rejects(load(),/一致しません/);
  else assert.equal((await load())[0].created_utc,summary.created_utc);
  assert.equal(attempts,mode==='normal'?1:2);
  console.log('PASS',mode);
 }
}
checkRefresh().catch(error=>{console.error(error);process.exitCode=1;});
