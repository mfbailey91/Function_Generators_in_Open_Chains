(function(root){
  "use strict";
  function requireStored(table,id,label){
    const value=table && table[id];
    if(!value) throw new Error("missing stored "+label+" "+id);
    return value;
  }
  function selectStoredPacket(payload,selectionId,armId){
    const inspector=payload.inspector;
    const selection=requireStored(inspector.selections,selectionId,"selection");
    if(!inspector.arm_ids.includes(armId)) throw new Error("unknown stored arm "+armId);
    const recordId=requireStored(selection.record_ids_by_arm,armId,"record id");
    const planningId=requireStored(
      selection.linked_planning_record_ids_by_arm,armId,"planning record id");
    const threeArmRecords={}; const threeArmPlanning={};
    for(const candidateArm of inspector.arm_ids){
      threeArmRecords[candidateArm]=requireStored(payload.records,
        requireStored(selection.record_ids_by_arm,candidateArm,"record id"),
        "record");
      const planningIds=requireStored(
        selection.linked_planning_record_ids_by_arm_and_policy,candidateArm,
        "planning policy map");
      threeArmPlanning[candidateArm]={};
      for(const policy of Object.keys(planningIds)){
        threeArmPlanning[candidateArm][policy]=requireStored(
          payload.records,planningIds[policy],"planning record");
      }
    }
    return {selection_id:selectionId,arm_id:armId,
      physical_witness:requireStored(payload.tasks,selection.task_id,"task").physical_witness,
      selected_record:requireStored(payload.records,recordId,"record"),
      linked_planning_record:requireStored(
        payload.records,planningId,"planning record"),
      three_arm_records:threeArmRecords,
      three_arm_linked_planning_records:threeArmPlanning,
      trajectory_view:requireStored(payload.trajectory_views,selection.view_id,"view")};
  }
  function renderStoredPlots(packet,normalized){
    for(const coordinate of ["U","Q","X"]){
      const target=document.getElementById("plot-"+coordinate.toLowerCase());
      if(!target) continue;
      target.textContent="";
      const view=packet.trajectory_view;
      const border=document.createElementNS(
        "http://www.w3.org/2000/svg","rect");
      border.setAttribute("x","42"); border.setAttribute("y","42");
      border.setAttribute("width","276"); border.setAttribute("height","276");
      border.setAttribute("fill","white"); border.setAttribute("stroke","#777");
      target.appendChild(border);
      for(const arm of Object.keys(view.traces)){
        const points=view.traces[arm].coordinates[coordinate][normalized ?
          "normalized_display_points":"true_scale_display_points"];
        if(!points.length) continue;
        const line=document.createElementNS("http://www.w3.org/2000/svg","polyline");
        line.setAttribute("points",points.map(point=>point.join(",")).join(" "));
        line.setAttribute("fill","none"); line.setAttribute("stroke",ARM_COLORS[arm]);
        line.setAttribute("stroke-width","2"); target.appendChild(line);
      }
      const scale=view.coordinate_scales[coordinate];
      const labels=scale[normalized ?
        "normalized_axis_labels":"true_scale_axis_labels"];
      if(labels){
        appendStoredText(target,"42","340",labels.x_min,"start");
        appendStoredText(target,"318","340",labels.x_max,"end");
        appendStoredText(target,"37","318",labels.y_min,"end");
        appendStoredText(target,"37","46",labels.y_max,"end");
      }
      appendStoredText(target,"180","355",coordinate+(normalized ?
        " · normalized (shared divisor)":" · recorded true scale"),"middle");
    }
  }
  function appendStoredText(target,x,y,value,anchor){
    const label=document.createElementNS("http://www.w3.org/2000/svg","text");
    label.setAttribute("x",x); label.setAttribute("y",y);
    label.setAttribute("text-anchor",anchor); label.setAttribute("font-size","9");
    label.textContent=value; target.appendChild(label);
  }
  const ARM_COLORS={"fourbar":"#2563eb","span_matched_gearbox":"#dc2626",
    "identity_on_shared_q":"#16803c"};
  async function render(){
    const catalog=JSON.parse(document.getElementById("integrated-catalog").textContent);
    const response=await fetch(catalog.payload_path,{cache:"no-store"});
    if(!response.ok) throw new Error(
      "cannot load stored payload: HTTP "+response.status);
    const payload=await response.json();
    const selection=document.getElementById("selection");
    const arm=document.getElementById("arm");
    const normalized=document.getElementById("normalized");
    for(const id of payload.inspector.selection_ids){
      const option=document.createElement("option");
      option.value=id; option.textContent=id;
      selection.appendChild(option);
    }
    for(const id of payload.inspector.arm_ids){
      const option=document.createElement("option");
      option.value=id; option.textContent=id;
      arm.appendChild(option);
    }
    function update(){
      const packet=selectStoredPacket(payload,selection.value,arm.value);
      document.getElementById("packet").textContent=JSON.stringify(packet,null,2);
      renderStoredPlots(packet,normalized.checked);
    }
    selection.value=payload.inspector.default_selection_id;
    arm.value=payload.inspector.arm_ids[0];
    selection.addEventListener("change",update); arm.addEventListener("change",update);
    normalized.addEventListener("change",update); update();
  }
  root.V46Integrated={selectStoredPacket,renderStoredPlots};
  if(typeof document!=="undefined") render().catch(error=>{
    const packet=document.getElementById("packet");
    if(packet) packet.textContent=JSON.stringify(
      {status:"view_load_error",detail:String(error)},null,2);
  });
})(typeof globalThis!=="undefined"?globalThis:this);
