const {test}=require('node:test');
const assert=require('node:assert/strict');
const {match,keepStationary}=require('../tools/enemy_binding_core.js');

const markers=[
  {id:'m1',oi:1282,enemy_oi:781,x:944,y:767,layer:0},
  {id:'m2',oi:1282,enemy_oi:781,x:950,y:767,layer:0},
  {id:'m3',oi:1300,enemy_oi:793,x:1200,y:400,layer:0},
];

test('an enemy binds to exactly one marker of its own type and geometry',()=>{
  assert.equal(match({oi:781,x:944,y:767,layer:0},markers).id,'m1');
  assert.equal(match({oi:793,x:1200,y:400,layer:0},markers).id,'m3');
  assert.equal(match({oi:781,x:951,y:767,layer:0},markers),null);
  assert.equal(match({oi:793,x:944,y:767,layer:0},markers),null);
});

test('a duplicate marker is rejected and an old 781-only marker stays compatible',()=>{
  assert.equal(match({oi:781,x:944,y:767,layer:0},[...markers,markers[0]]),null);
  assert.equal(match({oi:781,x:944,y:767,layer:0},[{id:'old',oi:1282,x:944,y:767,layer:0}]).id,'old');
  assert.equal(match({oi:793,x:944,y:767,layer:0},[{id:'old',oi:1282,x:944,y:767,layer:0}]),null);
});

test('a dead or absent marker holder is replaced and a living one is kept',()=>{
  assert.equal(keepStationary([]),'bind');
  assert.equal(keepStationary([{inTable:true,living:false,queued:false,inactive:false}]),'bind');
  assert.equal(keepStationary([{inTable:false,living:true,queued:false,inactive:false}]),'bind');
  assert.equal(keepStationary([{inTable:true,living:true,queued:true,inactive:false}]),'bind');
  assert.equal(keepStationary([{inTable:true,living:true,queued:false,inactive:true}]),'bind');
  assert.equal(keepStationary([{inTable:true,living:true,queued:false,inactive:false}]),'keep');
  assert.equal(keepStationary([
    {inTable:true,living:true,queued:false,inactive:false},
    {inTable:true,living:true,queued:false,inactive:false},
  ]),'keep');
  assert.equal(keepStationary(null),'keep');
});

test('invalid marker tables and rows are rejected before binding',()=>{
  assert.throws(()=>match({oi:781,x:0,y:0},markers));
  assert.throws(()=>match({oi:781,x:0,y:0,layer:0},null));
  assert.throws(()=>match({oi:781,x:0,y:0,layer:0},[{oi:1282,x:0,y:0,layer:0}]));
  assert.throws(()=>match({oi:781,x:0,y:0,layer:0},[{id:'',oi:1282,x:0,y:0,layer:0}]));
});
