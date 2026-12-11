'use strict';
(() => {
  const dataNode=document.getElementById('trade-space-inspector-data');
  const state=document.getElementById('inspector-state');
  function fail(message){ if(state){state.className='error';state.textContent=message;} }
  if(!dataNode){fail('Stored inspector payload is absent.');return;}
  let data;
  try{data=JSON.parse(dataNode.textContent);}catch(error){fail('Stored inspector payload is invalid.');return;}
  function option(select,value,label){const node=document.createElement('option');node.value=value;node.textContent=label;select.append(node);}
  function refill(select,values,preferred){select.replaceChildren();for(const value of values)option(select,value,value);select.value=values.includes(preferred)?preferred:(values[0]||'');}
  function unique(values){return [...new Set(values)];}
  function indexPage(){
    const form=document.getElementById('inspector-form');
    const bank=document.getElementById('bank-select');const caseSelect=document.getElementById('case-select');
    const task=document.getElementById('task-select');const arm=document.getElementById('arm-select');const link=document.getElementById('open-selection');
    if(!form||!bank||!caseSelect||!task||!arm||!link){fail('Inspector controls are incomplete.');return;}
    refill(bank,data.bank_ids,'');refill(arm,data.mechanism_ids,'');
    function sync(){
      const bankTasks=data.tasks.filter(row=>row.bank_id===bank.value);
      refill(caseSelect,unique(bankTasks.map(row=>row.case_id)),caseSelect.value);
      const caseTasks=bankTasks.filter(row=>row.case_id===caseSelect.value);
      refill(task,caseTasks.map(row=>row.task_id),task.value);
      const selected=caseTasks.find(row=>row.task_id===task.value);
      if(!selected){link.removeAttribute('href');state.textContent='No stored selection.';return;}
      const selectionId=selected.selection_ids[arm.value];
      link.href=selected.block_href+'#'+encodeURIComponent(selectionId);
      state.className='status';state.textContent='Ready to open '+selectionId+'.';
    }
    bank.addEventListener('change',sync);caseSelect.addEventListener('change',sync);task.addEventListener('change',sync);arm.addEventListener('change',sync);
    form.addEventListener('submit',event=>{event.preventDefault();if(link.href)window.location.assign(link.href);});sync();
  }
  function cell(row,text){const td=document.createElement('td');td.textContent=text;row.append(td);}
  function blockPage(){
    const form=document.getElementById('inspector-form');const task=document.getElementById('task-select');const arm=document.getElementById('arm-select');
    const output=document.getElementById('selection-output');const raw=document.getElementById('selection-json');
    if(!form||!task||!arm||!output||!raw){fail('Inspector controls are incomplete.');return;}
    refill(task,data.task_ids,'');refill(arm,data.mechanism_ids,'');
    function clearSelection(message){output.replaceChildren();raw.textContent='';fail(message);}
    function render(){
      const selectionId=[data.bank_id,data.case_id,task.value,arm.value].join('::');
      const selected=data.selections.find(row=>row.selection_id===selectionId);
      if(!selected){clearSelection('Stored selection '+selectionId+' is absent.');return;}
      state.className='status';state.textContent='Loaded '+selectionId+'.';
      const renderedHash='#'+encodeURIComponent(selectionId);if(location.hash!==renderedHash)location.hash=renderedHash;
      output.replaceChildren();
      const title=document.createElement('h2');title.textContent=selected.selection_id;output.append(title);
      const ids=document.createElement('p');ids.textContent='Loaded record IDs: '+selected.loaded_record_ids.join(', ');output.append(ids);
      const physical=document.createElement('p');physical.textContent='Typed physical status — velocity: '+selected.physical_status.velocity+'; force: '+selected.physical_status.force+'.';output.append(physical);
      const table=document.createElement('table');const head=document.createElement('thead');const header=document.createElement('tr');
      for(const label of ['Comparison','Joint status','X stored value / status','Y stored value / status','Source trial IDs']){const th=document.createElement('th');th.textContent=label;header.append(th);}head.append(header);table.append(head);
      const body=document.createElement('tbody');
      for(const record of selected.comparisons){const row=document.createElement('tr');cell(row,record.comparison_id+' · '+record.record_id);cell(row,record.jointly_defined?'jointly defined':'typed gap');cell(row,record.x.metric_id+': '+record.x.display_value+' ['+record.x.unit+']; '+record.x.status+'; '+record.x.favorable_direction);cell(row,record.y.metric_id+': '+record.y.display_value+' ['+record.y.unit+']; '+record.y.status+'; '+record.y.favorable_direction);cell(row,record.x.source_trial_id+' | '+record.y.source_trial_id);body.append(row);}table.append(body);output.append(table);
      const digests=document.createElement('p');digests.textContent='Source row SHA-256: '+selected.source_row_sha256+'; physical witness SHA-256: '+selected.physical_witness_sha256+'.';output.append(digests);
      raw.textContent=JSON.stringify(selected,null,2);
    }
    function applyFragment(){
      if(!location.hash){
        const initial=data.selections.find(row=>row.selection_id===data.default_selection_id);
        if(!initial){clearSelection('This retained block has no valid default selection.');return;}
        task.value=initial.task_id;arm.value=initial.arm_id;render();return;
      }
      let requested;
      try{requested=decodeURIComponent(location.hash.slice(1));}
      catch(error){clearSelection('This inspector link is malformed. Choose a valid task and mechanism, then load it.');return;}
      const selected=data.selections.find(row=>row.selection_id===requested);
      if(!selected){clearSelection('This inspector link does not match a stored selection in this block. Choose a valid task and mechanism, then load it.');return;}
      task.value=selected.task_id;arm.value=selected.arm_id;render();
    }
    task.addEventListener('change',render);arm.addEventListener('change',render);form.addEventListener('submit',event=>{event.preventDefault();render();});window.addEventListener('hashchange',applyFragment);applyFragment();
  }
  if(document.body.dataset.inspectorPage==='index')indexPage();else if(document.body.dataset.inspectorPage==='block')blockPage();else fail('Unknown inspector page.');
})();
