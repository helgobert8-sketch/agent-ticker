const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const script = require("node:fs").readFileSync(require("node:path").join(__dirname,"../static/subscription-map.js"),"utf8");

function page(hash="") {
  const scrolled=[], events={};
  const detail=(id,parentElement=null)=>({tagName:"DETAILS",id,parentElement,open:false,scrollIntoView(){scrolled.push(id);}});
  const price=detail("price_plans"), bots=detail("bot_teams"), method=detail("map-method");
  const nested=detail("source-details",bots);
  const source={tagName:"P",parentElement:nested,scrollIntoView(){scrolled.push("source-line");}};
  const ids={price_plans:price,bot_teams:bots,"map-method":method,"source-line":source};
  const categories=[price,bots];
  const jump={hash:"#bot_teams",addEventListener(type,fn){this[type]=fn;}};
  const expand={dataset:{mapOpen:"true"}},collapse={dataset:{mapOpen:"false"}};
  const controls={hidden:true,contains:button=>[expand,collapse].includes(button),addEventListener(type,fn){this[type]=fn;}};
  const location={hash};
  const document={
    querySelectorAll:selector=>selector==="details.map-category"?categories:[jump],
    querySelector:()=>controls,
    getElementById:id=>ids[id],
  };
  vm.runInNewContext(script,{document,location,addEventListener:(type,fn)=>{events[type]=fn;}});
  return {price,bots,method,nested,scrolled,events,location,controls,jump,expand,collapse};
}

test("fresh map stays collapsed while an incoming category link opens only its destination",()=>{
  const fresh=page();
  assert.equal(fresh.price.open,false);
  assert.equal(fresh.bots.open,false);
  assert.equal(fresh.controls.hidden,false);
  const linked=page("#price%5Fplans");
  assert.equal(linked.price.open,true);
  assert.equal(linked.bots.open,false);
  assert.deepEqual(linked.scrolled,["price_plans"]);
});

test("hash navigation and a repeated link reopen a manually collapsed destination",()=>{
  const p=page("#price_plans");
  p.location.hash="#bot_teams";p.events.hashchange();
  assert.equal(p.price.open,true);
  assert.equal(p.bots.open,true);
  p.bots.open=false;p.jump.click({button:0});
  assert.equal(p.bots.open,true);
  p.bots.open=false;p.jump.click({button:0,ctrlKey:true});
  assert.equal(p.bots.open,false);
  p.location.hash="#price_plans";p.events.hashchange();
  assert.equal(p.scrolled.at(-1),"price_plans");
});

test("nested evidence and the method legend reveal every closed ancestor",()=>{
  const p=page("#source-line");
  assert.equal(p.bots.open,true);
  assert.equal(p.nested.open,true);
  assert.deepEqual(p.scrolled,["source-line"]);
  p.location.hash="#map-method";p.events.hashchange();
  assert.equal(p.method.open,true);
  assert.equal(p.scrolled.at(-1),"map-method");
});

test("expand and collapse all affect only comparison categories",()=>{
  const p=page("#map-method");
  p.controls.click({target:{closest:()=>p.expand}});
  assert.equal(p.price.open,true);assert.equal(p.bots.open,true);
  p.controls.click({target:{closest:()=>p.collapse}});
  assert.equal(p.price.open,false);assert.equal(p.bots.open,false);
  assert.equal(p.method.open,true);
  assert.equal(p.location.hash,"#map-method");
  assert.doesNotThrow(()=>p.controls.click({target:{closest:()=>null}}));
});

test("unknown and malformed fragments leave the map usable",()=>{
  for(const hash of ["#missing","#%E0%A4%A"]) {
    const p=page(hash);
    assert.equal(p.price.open,false);assert.equal(p.bots.open,false);
    assert.deepEqual(p.scrolled,[]);
  }
});
