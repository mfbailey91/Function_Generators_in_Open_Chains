(function(root){
  "use strict";
  function requireStored(table,id,label){
    const value=table && table[id];
    if(!value) throw new Error("missing stored "+label+" "+id);
    return value;
  }
  function storedRow(table,id,label){
    const values=requireStored(table && table.rows,id,label);
    if(!Array.isArray(table.columns) || !Array.isArray(values) ||
       values.length!==table.columns.length){
      throw new Error("invalid stored "+label+" "+id);
    }
    const record={}; record[table.identity_column]=id;
    for(let index=0;index<table.columns.length;index+=1){
      record[table.columns[index]]=values[index];
    }
    return record;
  }
  function selectStoredPacket(data,selectionId){
    const inspector=data.inspector && data.inspector.inspector;
    const selection=requireStored(
      inspector && inspector.selections,selectionId,"selection");
    const arms={};
    for(const mechanism of inspector.mechanism_ids){
      const fieldId=requireStored(
        selection.field_ids_by_mechanism,mechanism,"field id");
      const field=storedRow(data.fields.records,fieldId,"field");
      const runIds=selection.trajectory_run_ids_by_mechanism[mechanism] || [];
      const trajectories=runIds.map(runId=>
        storedRow(data.trajectories.records,runId,"trajectory"));
      arms[mechanism]={field_id:fieldId,field,run_ids:runIds,trajectories};
    }
    return {selection_id:selectionId,grid_index:selection.grid_index,
      potential_id:selection.potential_id,policy_id:selection.policy_id,arms};
  }
  async function loadStoredChunks(catalog){
    const names=["fields","trajectories","inspector"];
    const chunks=await Promise.all(names.map(async name=>{
      const response=await fetch(catalog.chunk_paths[name],{cache:"no-store"});
      if(!response.ok) throw new Error(
        "cannot load stored "+name+" chunk: HTTP "+response.status);
      return response.json();
    }));
    return {catalog,fields:chunks[0],trajectories:chunks[1],inspector:chunks[2]};
  }
  function render(){
    const source=document.getElementById("potential-flow-catalog");
    const select=document.getElementById("inspector-selection");
    const output=document.getElementById("inspector-output");
    if(!source || !select || !output) return;
    const catalog=JSON.parse(source.textContent);
    loadStoredChunks(catalog).then(data=>{
      const inspector=data.inspector.inspector;
      select.textContent="";
      for(const selectionId of inspector.selection_ids){
        const option=document.createElement("option");
        option.value=selectionId; option.textContent=selectionId;
        select.appendChild(option);
      }
      select.value=inspector.default_selection_id || "";
      select.disabled=false;
      function update(){
        try{ output.textContent=JSON.stringify(
          selectStoredPacket(data,select.value),null,2); }
        catch(error){ output.textContent=JSON.stringify({status:"selection_error",
          detail:String(error && error.message || error)},null,2); }
      }
      select.addEventListener("change",update); update();
    }).catch(error=>{
      output.textContent=JSON.stringify({status:"chunk_load_error",
        detail:String(error && error.message || error)},null,2);
    });
  }
  root.V45PotentialFlow={loadStoredChunks,selectStoredPacket};
  if(typeof document!=="undefined") render();
})(typeof globalThis!=="undefined"?globalThis:this);
