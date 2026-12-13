/* The native near-border predicate is clearance > margin. Selecting the
 * viewport with maximum clearance evaluates its exact union for every margin,
 * including the negated/outside-both case. Camera rendering is unaffected.
 */
(function(root){
  'use strict';
  function clearance(object,view){
    return Math.min(object.x-view.x,view.x+view.width-object.x-object.width,
      object.y-view.y,view.y+view.height-object.y-object.height);
  }
  function choose(object,first,second){return clearance(object,second)>clearance(object,first)?second:first;}
  const api={clearance,choose};root.InterestCore=api;if(typeof module!=='undefined'&&module.exports)module.exports=api;
})(globalThis);
