/**
 * Data verification dashboard filters, record actions, and audit history.
 */
(function () {
  const { apiFetch, escapeHtml, showToast } = window.SSMS;
  const tableBody = document.getElementById("verificationTableBody");
  const editModal = new bootstrap.Modal(document.getElementById("verificationEditModal"));
  const historyModal = new bootstrap.Modal(document.getElementById("verificationHistoryModal"));
  const editForm = document.getElementById("verificationEditForm");
  const visualisations = document.getElementById("verificationVisualisations");
  const courseChart = document.getElementById("courseDistributionChart");
  const incomeChart = document.getElementById("incomeCertificateChart");
  const incomeLegend = document.getElementById("incomeCertificateLegend");
  const duplicateMergeControls = document.getElementById("duplicateMergeControls");
  const selectedDuplicateIds = new Set();
  let selectedFilter = "all";
  let visibleDuplicateRecords = [];
  let requestSequence = 0;
  let analyticsTimer = null;
  let analyticsLoading = false;
  let analyticsRefreshPending = false;

  function renderRecords(records) {
    visibleDuplicateRecords = selectedFilter === "duplicates" ? records : [];
    const visibleIds = new Set(visibleDuplicateRecords.map((record) => record.student_id));
    selectedDuplicateIds.forEach((studentId) => {
      if (!visibleIds.has(studentId)) selectedDuplicateIds.delete(studentId);
    });
    syncDuplicateSelection();

    if (!records.length) {
      tableBody.innerHTML = `
        <tr><td colspan="12" class="text-center text-muted py-4">
          No records match the selected verification filter.
        </td></tr>
      `;
      return;
    }

    tableBody.innerHTML = records.map((record) => {
      const issues = record.issues.length
        ? record.issues.map((issue) => `<span class="badge verification-issue-badge">${escapeHtml(issue)}</span>`).join(" ")
        : '<span class="text-success small fw-semibold">No issues detected</span>';
      const valid = record.status === "valid";
      return `
        <tr>
          <td class="duplicate-select-column ${selectedFilter === "duplicates" ? "" : "d-none"} text-center">
            <input class="form-check-input duplicate-record-select" type="checkbox"
                   value="${record.student_id}"
                   ${selectedDuplicateIds.has(record.student_id) ? "checked" : ""}
                   aria-label="Select duplicate student ${escapeHtml(record.student_name)}">
          </td>
          <td class="text-muted">${record.student_id}</td>
          <td><span class="badge ${valid ? "text-bg-success" : "text-bg-danger"}">${valid ? "VALID" : "NEEDS REVIEW"}</span></td>
          <td class="fw-semibold">${escapeHtml(record.student_name)}</td>
          <td>${escapeHtml(record.college_name)}</td>
          <td>${escapeHtml(record.location)}</td>
          <td>${escapeHtml(record.course)}</td>
          <td class="font-monospace">${escapeHtml(record.account_masked)}</td>
          <td class="font-monospace">${escapeHtml(record.ifsc_code)}</td>
          <td class="font-monospace">${escapeHtml(record.mobile_number)}</td>
          <td class="verification-issues">${issues}</td>
          <td>
            <div class="d-flex flex-wrap gap-1 verification-actions">
              <a class="btn btn-outline-primary btn-sm" href="/students/${record.student_id}" title="View complete student information">
                <i class="bi bi-eye"></i> View
              </a>
              <button type="button" class="btn btn-outline-secondary btn-sm" data-verification-action="edit" data-student-id="${record.student_id}" title="Edit or correct record">
                <i class="bi bi-pencil-square"></i> Edit
              </button>
              <button type="button" class="btn btn-outline-success btn-sm" data-verification-action="verify" data-student-id="${record.student_id}" title="Record manual review">
                <i class="bi bi-check2-circle"></i> Verify
              </button>
              <button type="button" class="btn btn-outline-warning btn-sm" data-verification-action="revalidate" data-student-id="${record.student_id}" title="Revalidate record">
                <i class="bi bi-arrow-repeat"></i> Revalidate
              </button>
              <button type="button" class="btn btn-outline-dark btn-sm" data-verification-action="history" data-student-id="${record.student_id}" title="View audit history">
                <i class="bi bi-clock-history"></i> History
              </button>
            </div>
          </td>
        </tr>
      `;
    }).join("");
  }

  function syncDuplicateSelection() {
    const duplicateMode = selectedFilter === "duplicates";
    duplicateMergeControls.classList.toggle("d-none", !duplicateMode);
    document.querySelectorAll(".duplicate-select-column").forEach((column) => {
      column.classList.toggle("d-none", !duplicateMode);
    });

    const selectedCount = selectedDuplicateIds.size;
    document.getElementById("selectedDuplicateCount").textContent =
      `${selectedCount} selected`;
    document.getElementById("btnMergeDuplicates").disabled = selectedCount < 2;
  }

  function updateSummary(summary) {
    document.getElementById("summary-total").textContent = summary.total_audited;
    document.getElementById("summary-valid").textContent = summary.valid_records;
    document.getElementById("summary-review").textContent = summary.needs_review;
    document.getElementById("summary-ifsc").textContent = summary.invalid_ifsc;
    document.getElementById("summary-duplicates").textContent = summary.duplicates;
    document.getElementById("summary-income-cert").textContent = summary.no_income_cert;
    document.getElementById("verification-total-records").textContent = summary.total_audited;
  }

  function updateFilterCounts(counts) {
    Object.entries(counts).forEach(([key, count]) => {
      const badge = document.getElementById(`audit-count-${key}`);
      if (badge) badge.textContent = count;
    });
  }

  function renderCourseChart(courses) {
    const width = Math.max(640, courses.length * 112 + 90);
    const height = 340;
    const left = 58;
    const right = 22;
    const top = 24;
    const plotBottom = 224;
    const plotHeight = plotBottom - top;
    const maxValue = courses.reduce(
      (maximum, item) => Math.max(maximum, item.students),
      1,
    );
    const tickCount = Math.min(maxValue, 5);
    const slotWidth = courses.length ? (width - left - right) / courses.length : 0;
    const svg = [];

    for (let tick = 0; tick <= tickCount; tick += 1) {
      const value = Math.round((maxValue * tick) / tickCount);
      const y = plotBottom - (value / maxValue) * plotHeight;
      svg.push(`
        <line x1="${left}" y1="${y}" x2="${width - right}" y2="${y}" class="verification-chart-grid"></line>
        <text x="${left - 10}" y="${y + 4}" text-anchor="end" class="verification-chart-tick">${value}</text>
      `);
    }

    if (!courses.length) {
      svg.push(`<text x="${width / 2}" y="150" text-anchor="middle" class="verification-chart-empty">No student records available</text>`);
    }

    courses.forEach((item, index) => {
      const x = left + slotWidth * index + slotWidth * 0.22;
      const barWidth = Math.min(58, slotWidth * 0.56);
      const barHeight = (item.students / maxValue) * plotHeight;
      const y = plotBottom - barHeight;
      const labelX = left + slotWidth * index + slotWidth / 2;
      const label = escapeHtml(item.course);
      svg.push(`
        <rect x="${x}" y="${y}" width="${barWidth}" height="${barHeight}" rx="4" class="verification-chart-bar" tabindex="0" role="img" aria-label="${label}: ${item.students} students">
          <title>${label}: ${item.students} student${item.students === 1 ? "" : "s"}</title>
        </rect>
        <text x="${labelX}" y="${Math.max(top - 3, y - 7)}" text-anchor="middle" class="verification-chart-value">${item.students}</text>
        <text x="${labelX}" y="${plotBottom + 18}" text-anchor="end" class="verification-chart-course-label" transform="rotate(-35 ${labelX} ${plotBottom + 18})">${label}</text>
      `);
    });

    svg.push(`
      <line x1="${left}" y1="${top}" x2="${left}" y2="${plotBottom}" class="verification-chart-axis"></line>
      <line x1="${left}" y1="${plotBottom}" x2="${width - right}" y2="${plotBottom}" class="verification-chart-axis"></line>
      <text x="16" y="${top + plotHeight / 2}" text-anchor="middle" transform="rotate(-90 16 ${top + plotHeight / 2})" class="verification-chart-axis-label">Students</text>
      <text x="${(left + width - right) / 2}" y="333" text-anchor="middle" class="verification-chart-axis-label">Course</text>
    `);

    courseChart.setAttribute("viewBox", `0 0 ${width} ${height}`);
    courseChart.style.width = `${width}px`;
    courseChart.innerHTML = svg.join("");
  }

  function polarPoint(cx, cy, radius, angle) {
    return {
      x: cx + radius * Math.cos(angle),
      y: cy + radius * Math.sin(angle),
    };
  }

  function doughnutSlicePath(startAngle, endAngle) {
    const cx = 130;
    const cy = 130;
    const outerRadius = 92;
    const innerRadius = 58;
    const startOuter = polarPoint(cx, cy, outerRadius, startAngle);
    const endOuter = polarPoint(cx, cy, outerRadius, endAngle);
    const endInner = polarPoint(cx, cy, innerRadius, endAngle);
    const startInner = polarPoint(cx, cy, innerRadius, startAngle);
    const largeArc = endAngle - startAngle > Math.PI ? 1 : 0;
    return [
      `M ${startOuter.x} ${startOuter.y}`,
      `A ${outerRadius} ${outerRadius} 0 ${largeArc} 1 ${endOuter.x} ${endOuter.y}`,
      `L ${endInner.x} ${endInner.y}`,
      `A ${innerRadius} ${innerRadius} 0 ${largeArc} 0 ${startInner.x} ${startInner.y}`,
      "Z",
    ].join(" ");
  }

  function renderIncomeChart(distribution) {
    const total = distribution.yes + distribution.no;
    const categories = [
      { key: "yes", label: "Yes — attached", value: distribution.yes, color: "#198754" },
      { key: "no", label: "No — not attached", value: distribution.no, color: "#7f1d3f" },
    ];
    const parts = [];

    if (total === 0) {
      parts.push('<circle cx="130" cy="130" r="75" fill="none" stroke="#e2e8f0" stroke-width="34"><title>No student records</title></circle>');
    } else {
      let startAngle = -Math.PI / 2;
      categories.forEach((category) => {
        if (!category.value) return;
        const endAngle = startAngle + (category.value / total) * Math.PI * 2;
        const percentage = ((category.value / total) * 100).toFixed(1);
        const description = `${category.label}: ${category.value} students (${percentage}%)`;
        if (category.value === total) {
          parts.push(`<circle cx="130" cy="130" r="75" fill="none" stroke="${category.color}" stroke-width="34" tabindex="0" role="img" aria-label="${escapeHtml(description)}"><title>${escapeHtml(description)}</title></circle>`);
        } else {
          parts.push(`<path d="${doughnutSlicePath(startAngle, endAngle)}" fill="${category.color}" tabindex="0" role="img" aria-label="${escapeHtml(description)}"><title>${escapeHtml(description)}</title></path>`);
        }
        startAngle = endAngle;
      });
    }

    parts.push(`
      <text x="130" y="124" text-anchor="middle" class="verification-doughnut-total">${total}</text>
      <text x="130" y="148" text-anchor="middle" class="verification-doughnut-caption">Students</text>
    `);
    incomeChart.innerHTML = parts.join("");
    incomeLegend.innerHTML = categories.map((category) => {
      const percentage = total ? ((category.value / total) * 100).toFixed(1) : "0.0";
      return `
        <div class="verification-chart-legend-item" title="${category.value} students (${percentage}%)">
          <span class="verification-chart-legend-swatch" style="background-color:${category.color}"></span>
          <span>${escapeHtml(category.label)}: <strong>${category.value}</strong> (${percentage}%)</span>
        </div>
      `;
    }).join("");
  }

  async function refreshVisualisations(showError = false) {
    if (analyticsLoading) {
      analyticsRefreshPending = true;
      return;
    }
    analyticsLoading = true;
    try {
      const data = await apiFetch("/api/verification-audit/visualisations");
      renderCourseChart(data.courses);
      renderIncomeChart(data.income_certificates);
    } catch (error) {
      courseChart.innerHTML = `<text x="50%" y="50%" text-anchor="middle" class="verification-chart-empty">${escapeHtml(error.message)}</text>`;
      incomeLegend.innerHTML = `<p class="text-danger small mb-0">${escapeHtml(error.message)}</p>`;
      if (showError) showToast(error.message, "danger");
    } finally {
      analyticsLoading = false;
      if (analyticsRefreshPending) {
        analyticsRefreshPending = false;
        refreshVisualisations();
      }
    }
  }

  function startAnalyticsRefresh() {
    refreshVisualisations(true);
    if (analyticsTimer) window.clearInterval(analyticsTimer);
    analyticsTimer = window.setInterval(() => {
      if (document.visibilityState === "visible") refreshVisualisations();
    }, 30000);
  }

  visualisations.addEventListener("shown.bs.collapse", startAnalyticsRefresh);
  visualisations.addEventListener("hidden.bs.collapse", () => {
    if (analyticsTimer) window.clearInterval(analyticsTimer);
    analyticsTimer = null;
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && visualisations.classList.contains("show")) {
      refreshVisualisations();
    }
  });

  async function loadAudit(filter = selectedFilter) {
    if (filter !== selectedFilter) selectedDuplicateIds.clear();
    selectedFilter = filter;
    const sequence = ++requestSequence;
    visibleDuplicateRecords = [];
    syncDuplicateSelection();
    tableBody.innerHTML = '<tr><td colspan="12" class="text-center text-muted py-4">Loading student validation results…</td></tr>';
    try {
      const payload = await apiFetch(`/api/verification-audit?issue=${encodeURIComponent(filter)}`);
      if (sequence !== requestSequence) return;
      updateSummary(payload.summary);
      updateFilterCounts(payload.counts);
      renderRecords(payload.records);
      document.getElementById("verification-result-count").textContent =
        `${payload.total} matching record${payload.total === 1 ? "" : "s"}`;
      document.querySelectorAll("[data-audit-filter]").forEach((button) => {
        const active = button.dataset.auditFilter === filter;
        button.classList.toggle("active", active);
        button.setAttribute("aria-pressed", String(active));
      });
    } catch (error) {
      if (sequence === requestSequence) {
        tableBody.innerHTML = `<tr><td colspan="12" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
        document.getElementById("verification-result-count").textContent = "Audit unavailable";
        showToast(error.message, "danger");
      }
    }
  }

  function displayValue(value) {
    return value === null || value === undefined ? "" : String(value);
  }

  async function openEdit(studentId) {
    const payload = await apiFetch(`/api/verification-audit/students/${studentId}/editable`);
    const student = payload.student;
    document.getElementById("verificationEditTitle").textContent =
      `Edit / Correct: ${student.student_name || `Student #${studentId}`}`;
    document.getElementById("editStudentId").value = studentId;

    const fields = {
      student_name: "editStudentName",
      college_name: "editCollegeName",
      location: "editLocation",
      course: "editCourse",
      account_no: "editAccount",
      ifsc_code: "editIfsc",
      mobile_number: "editMobile",
      income_certificate_attached: "editIncomeCert",
      community_certificate_attached: "editCommunityCert",
    };
    const original = {};
    Object.entries(fields).forEach(([field, elementId]) => {
      const value = displayValue(student[field]);
      document.getElementById(elementId).value = value;
      original[field] = value;
    });
    editForm.dataset.original = JSON.stringify(original);
    editModal.show();
  }

  async function showHistory(studentId) {
    const body = document.getElementById("verificationHistoryBody");
    body.innerHTML = '<p class="text-muted mb-0">Loading history…</p>';
    historyModal.show();
    const payload = await apiFetch(`/api/verification-audit/students/${studentId}/history`);
    if (!payload.history.length) {
      body.innerHTML = '<p class="text-muted mb-0">No verification or correction history has been recorded.</p>';
      return;
    }
    body.innerHTML = `
      <div class="table-responsive">
        <table class="table table-sm align-middle">
          <thead><tr><th>Date / Time</th><th>Action</th><th>Issue / Field</th><th>Previous</th><th>Corrected</th><th>User</th></tr></thead>
          <tbody>
            ${payload.history.map((entry) => `
              <tr>
                <td>${escapeHtml(new Date(entry.created_at).toLocaleString())}</td>
                <td>${escapeHtml(entry.action)}</td>
                <td>${escapeHtml(entry.issue)}</td>
                <td>${escapeHtml(entry.previous_value || "—")}</td>
                <td>${escapeHtml(entry.corrected_value || "—")}</td>
                <td>${escapeHtml(entry.performed_by)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;
  }

  document.querySelectorAll("[data-audit-filter]").forEach((button) => {
    button.addEventListener("click", () => loadAudit(button.dataset.auditFilter));
  });

  tableBody.addEventListener("change", (event) => {
    const checkbox = event.target.closest(".duplicate-record-select");
    if (!checkbox) return;
    const studentId = Number(checkbox.value);
    if (checkbox.checked) {
      selectedDuplicateIds.add(studentId);
    } else {
      selectedDuplicateIds.delete(studentId);
    }
    syncDuplicateSelection();
  });

  document.getElementById("btnMergeDuplicates").addEventListener("click", async () => {
    const studentIds = Array.from(selectedDuplicateIds);
    if (studentIds.length < 2) return;
    if (!window.confirm(
      `Merge ${studentIds.length} selected duplicate student records? The newest student record will be kept.`
    )) return;

    const button = document.getElementById("btnMergeDuplicates");
    button.disabled = true;
    try {
      const result = await apiFetch("/api/verification-audit/duplicates/merge", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ student_ids: studentIds }),
      });
      selectedDuplicateIds.clear();
      showToast(result.message, "success");
      await loadAudit("duplicates");
      if (visualisations.classList.contains("show")) await refreshVisualisations();
    } catch (error) {
      showToast(error.message, "danger");
    } finally {
      syncDuplicateSelection();
    }
  });

  tableBody.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-verification-action]");
    if (!button) return;
    const { verificationAction: action, studentId } = button.dataset;
    button.disabled = true;
    try {
      if (action === "edit") {
        await openEdit(studentId);
      } else if (action === "history") {
        await showHistory(studentId);
      } else if (action === "verify") {
        const result = await apiFetch(`/api/verification-audit/students/${studentId}/verify`, {
          method: "POST",
        });
        showToast(result.message, "success");
        await loadAudit();
      } else if (action === "revalidate") {
        const result = await apiFetch(`/api/verification-audit/students/${studentId}/revalidate`, {
          method: "POST",
        });
        showToast(result.message, "success");
        await loadAudit();
      }
    } catch (error) {
      showToast(error.message, "danger");
    } finally {
      button.disabled = false;
    }
  });

  editForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const studentId = document.getElementById("editStudentId").value;
    const original = JSON.parse(editForm.dataset.original || "{}");
    const fields = new FormData(editForm);
    const updates = {};
    for (const [field, value] of fields.entries()) {
      if (field !== "student_name" && field !== "college_name" && field !== "location"
          && field !== "course" && field !== "account_no" && field !== "ifsc_code"
          && field !== "mobile_number" && field !== "income_certificate_attached"
          && field !== "community_certificate_attached") continue;
      if (String(value) !== original[field]) updates[field] = value;
    }
    if (Object.hasOwn(updates, "course")) updates.degree = updates.course;
    if (!Object.keys(updates).length) {
      editModal.hide();
      return;
    }

    const saveButton = document.getElementById("saveStudentCorrection");
    saveButton.disabled = true;
    try {
      const result = await apiFetch(`/api/students/${studentId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(updates),
      });
      await apiFetch(`/api/verification-audit/students/${studentId}/revalidate`, {
        method: "POST",
      });
      editModal.hide();
      showToast(result.message, "success");
      await loadAudit();
      if (visualisations.classList.contains("show")) await refreshVisualisations();
    } catch (error) {
      showToast(error.message, "danger");
    } finally {
      saveButton.disabled = false;
    }
  });

  loadAudit();
})();
