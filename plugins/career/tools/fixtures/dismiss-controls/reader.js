async(hashes,catalog,core)=>{
  const observation=(__OBSERVER__)({surface_selector:__SURFACE_SELECTOR__,control_selector:'#dismiss'});
  core.dismiss_controls=[];
  core.blocking_surfaces=core.blocked?['#surface']:[];
  if(observation.surface?.visible && observation.control){
    core.dismiss_controls.push({version:1,id:'fixture-explicit-policy',url:core.url,
      surface:observation.surface,
      control:{...observation.control,non_submitting:__PROVEN__,evidence:__EVIDENCE__},
      completion:{visible:false,timeout_seconds:__TIMEOUT__}});
  }
  return core;
}
