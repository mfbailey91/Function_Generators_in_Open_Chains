(() => {
  'use strict';
  const EXPECTED_SCHEMA = 'v4.4.velocity_atlas.inspector.v2';
  const EXPECTED_PROFILE = 'full_three_arm_directional_ik.v1';
  const SHARD_SCHEMA = 'v4.4.velocity_atlas.inspector_shard.v1';
  const SHARD_PROFILE = 'full_three_arm_directional_ik_sharded.v1';

  function requireUnique(items, description) {
    if (items.length !== 1) {
      throw new Error(description + ': expected exactly one record, found ' +
        items.length);
    }
    return items[0];
  }

  function selectedMetric(capability, metric, direction) {
    if (metric === 'isotropic_speed') {
      return {name: metric, direction: null, status: capability.status,
        value: capability.isotropic_speed};
    }
    if (metric !== 'directional_support' && metric !== 'directional_ray_speed') {
      throw new Error('unknown capability metric ' + metric);
    }
    return {name: metric, direction,
      status: capability.direction_status[direction],
      value: capability[metric][direction]};
  }

  function selectPacket(data, selection) {
    const profileOk =
      (data.schema_version === EXPECTED_SCHEMA &&
       data.projection_profile === EXPECTED_PROFILE) ||
      (data.schema_version === SHARD_SCHEMA &&
       data.projection_profile === SHARD_PROFILE);
    if (!profileOk) {
      throw new Error('unsupported inspector projection profile');
    }
    if (!data.mechanism_ids.includes(selection.mechanism_id || data.mechanism_ids[0])) {
      throw new Error('unknown mechanism selection');
    }
    if (!data.directions.includes(selection.direction)) {
      throw new Error('unknown direction ' + selection.direction);
    }
    if (!data.ik_policies.includes(selection.ik_policy)) {
      throw new Error('unknown IK policy ' + selection.ik_policy);
    }
    if (!data.rate_policies.includes(selection.rate_policy)) {
      throw new Error('unknown rate policy ' + selection.rate_policy);
    }
    const rows = data.mechanism_ids.map(mechanism => requireUnique(
      data.rows.filter(row => row.q_sample_id === selection.q_sample_id &&
        row.mechanism_id === mechanism),
      'sample ' + selection.q_sample_id + ', mechanism ' + mechanism
    ));
    const gridKey = JSON.stringify(rows[0].grid_index);
    if (rows.some(row => JSON.stringify(row.grid_index) !== gridKey)) {
      throw new Error('selected arms disagree on grid identity');
    }
    const arms = {};
    rows.forEach(row => {
      const request = requireUnique(row.ik_requests.filter(item =>
        item.direction === selection.direction &&
        item.policy === selection.ik_policy &&
        item.rate_policy === selection.rate_policy),
      'IK selection for ' + row.mechanism_id);
      const cap = row.capability;
      arms[row.mechanism_id] = {
        mechanism_id: row.mechanism_id,
        primary_eligible: row.primary_eligible,
        physical_status: cap.status,
        rank: cap.rank,
        capability: {
          metric: selectedMetric(cap, selection.metric, selection.direction),
          direction_vector: cap.directions[selection.direction],
          direction_status: cap.direction_status[selection.direction],
          directional_support: cap.directional_support[selection.direction],
          directional_ray_speed: cap.directional_ray_speed[selection.direction]
        },
        ik: request
      };
    });
    return {status: 'ok', case_id: data.case_id,
      q_sample_id: selection.q_sample_id, grid_index: rows[0].grid_index,
      selection, units: data.units, arms};
  }

  function shown(value) {
    if (value === undefined) return 'not_recorded';
    return JSON.stringify(value);
  }

  function addRow(documentObject, body, label, mechanisms, getter) {
    const tr = documentObject.createElement('tr');
    const th = documentObject.createElement('th');
    th.textContent = label;
    tr.appendChild(th);
    mechanisms.forEach(mechanism => {
      const td = documentObject.createElement('td');
      td.textContent = shown(getter(mechanism));
      tr.appendChild(td);
    });
    body.appendChild(tr);
  }

  function comparisonTable(documentObject, packet, mechanisms) {
    const table = documentObject.createElement('table');
    table.className = 'comparison-inspector';
    const caption = documentObject.createElement('caption');
    caption.textContent = packet.q_sample_id + ' at (i, j) = (' +
      packet.grid_index.join(', ') + ')';
    table.appendChild(caption);
    const head = documentObject.createElement('thead');
    const header = documentObject.createElement('tr');
    ['Field', ...mechanisms].forEach(value => {
      const th = documentObject.createElement('th');
      th.textContent = value;
      header.appendChild(th);
    });
    head.appendChild(header);
    table.appendChild(head);
    const body = documentObject.createElement('tbody');
    const result = mechanism => packet.arms[mechanism].ik.result;
    addRow(documentObject, body, 'Physical status', mechanisms,
      mechanism => packet.arms[mechanism].physical_status);
    addRow(documentObject, body, 'Selected metric status', mechanisms,
      mechanism => packet.arms[mechanism].capability.metric.status);
    addRow(documentObject, body, 'Selected metric value', mechanisms,
      mechanism => packet.arms[mechanism].capability.metric.value);
    addRow(documentObject, body, 'Direction vector', mechanisms,
      mechanism => packet.arms[mechanism].capability.direction_vector);
    addRow(documentObject, body, 'Directional support', mechanisms,
      mechanism => packet.arms[mechanism].capability.directional_support);
    addRow(documentObject, body, 'Directional ray speed', mechanisms,
      mechanism => packet.arms[mechanism].capability.directional_ray_speed);
    addRow(documentObject, body, 'IK request status', mechanisms,
      mechanism => packet.arms[mechanism].ik.status);
    addRow(documentObject, body, 'IK failure code', mechanisms,
      mechanism => packet.arms[mechanism].ik.failure_code);
    addRow(documentObject, body, 'IK failure detail', mechanisms,
      mechanism => packet.arms[mechanism].ik.failure_detail);
    addRow(documentObject, body, 'Solver status', mechanisms,
      mechanism => result(mechanism) && result(mechanism).solver_status);
    addRow(documentObject, body, 'Command status', mechanisms,
      mechanism => result(mechanism) && result(mechanism).command_status);
    addRow(documentObject, body, 'Requested rates', mechanisms,
      mechanism => result(mechanism) && result(mechanism).requested_rates);
    addRow(documentObject, body, 'Commanded rates', mechanisms,
      mechanism => result(mechanism) && result(mechanism).commanded_rates);
    addRow(documentObject, body, 'Achieved velocity', mechanisms,
      mechanism => result(mechanism) && result(mechanism).achieved_velocity);
    addRow(documentObject, body, 'Residual', mechanisms,
      mechanism => result(mechanism) && result(mechanism).residual);
    addRow(documentObject, body, 'Residual norm', mechanisms,
      mechanism => result(mechanism) && result(mechanism).residual_norm);
    addRow(documentObject, body, 'Applied scale', mechanisms,
      mechanism => result(mechanism) && result(mechanism).applied_scale);
    addRow(documentObject, body, 'Requested utilization', mechanisms,
      mechanism => result(mechanism) && result(mechanism).utilization_requested);
    addRow(documentObject, body, 'Commanded utilization', mechanisms,
      mechanism => result(mechanism) && result(mechanism).utilization_commanded);
    addRow(documentObject, body, 'Requested peak utilization', mechanisms,
      mechanism => result(mechanism) && result(mechanism).requested_peak_utilization);
    addRow(documentObject, body, 'Commanded peak utilization', mechanisms,
      mechanism => result(mechanism) && result(mechanism).commanded_peak_utilization);
    table.appendChild(body);
    return table;
  }

  globalThis.V44VelocityAtlas = Object.freeze({selectPacket});
  const dataNode = document.getElementById('atlas-data');
  const sampleSelect = document.getElementById('sample-select');
  const metricSelect = document.getElementById('metric-select');
  const directionSelect = document.getElementById('direction-select');
  const ikPolicySelect = document.getElementById('ik-policy-select');
  const ratePolicySelect = document.getElementById('rate-policy-select');
  const out = document.getElementById('inspector');
  function selection() {
    return {q_sample_id: sampleSelect.value, metric: metricSelect.value,
      direction: directionSelect.value, ik_policy: ikPolicySelect.value,
      rate_policy: ratePolicySelect.value};
  }
  function renderData(data) {
    try {
      const selected = selection();
      if (!selected.q_sample_id) {
        const prompt = document.createElement('p');
        prompt.className = 'inspector-prompt';
        prompt.textContent = 'Choose a physical sample to inspect.';
        out.replaceChildren(prompt);
        return;
      }
      const packet = selectPacket(data, selected);
      const raw = document.createElement('pre');
      raw.className = 'inspector-raw';
      raw.textContent = JSON.stringify(packet, null, 2);
      out.replaceChildren(comparisonTable(document, packet, data.mechanism_ids), raw);
    } catch (error) {
      const raw = document.createElement('pre');
      raw.className = 'inspector-error';
      raw.textContent = JSON.stringify({status: 'selection_error',
        detail: String(error && error.message ? error.message : error)}, null, 2);
      out.replaceChildren(raw);
    }
  }
  const controls = [sampleSelect, metricSelect, directionSelect,
    ikPolicySelect, ratePolicySelect];
  if (dataNode) {
    const data = JSON.parse(dataNode.textContent);
    const render = () => renderData(data);
    controls.forEach(control => control.addEventListener('change', render));
    render();
    return;
  }
  const indexUrl = out && out.dataset && out.dataset.inspectorIndex;
  if (!indexUrl || typeof fetch !== 'function') return;
  let index = null;
  let renderGeneration = 0;
  async function renderRemote() {
    const generation = ++renderGeneration;
    try {
      if (!index) {
        const response = await fetch(indexUrl);
        if (!response.ok) throw new Error('inspector index fetch failed');
        index = await response.json();
      }
      const sampleId = sampleSelect.value;
      const matches = index.shards.filter(shard =>
        shard.q_sample_ids.includes(sampleId));
      const shard = requireUnique(matches, 'inspector shard for ' + sampleId);
      const base = indexUrl.slice(0, indexUrl.lastIndexOf('/') + 1);
      const response = await fetch(base + shard.path);
      if (!response.ok) throw new Error('inspector page fetch failed');
      const data = await response.json();
      if (generation === renderGeneration) renderData(data);
    } catch (error) {
      if (generation !== renderGeneration) return;
      const raw = document.createElement('pre');
      raw.className = 'inspector-error';
      raw.textContent = JSON.stringify({status: 'transport_error',
        detail: String(error && error.message ? error.message : error)}, null, 2);
      out.replaceChildren(raw);
    }
  }
  controls.forEach(control => control.addEventListener('change', renderRemote));
  renderRemote();
})();
