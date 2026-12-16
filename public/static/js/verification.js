/**
 * Data verification dashboard filters, record actions, and audit history.
 */
(function () {
  const { apiFetch, escapeHtml, showToast } = window.SSMS;
  const academicYear = new URLSearchParams(window.location.search).get("academic_year");
  const tableBody = document.getElementById("verificationTableBody");
  const editModal = new bootstrap.Modal(document.getElementById("verificationEditModal"));
  const historyModal = new bootstrap.Modal(document.getElementById("verificationHistoryModal"));
  const editForm = document.getElementById("verificationEditForm");
  const duplicateMergeControls = document.getElementById("duplicateMergeControls");
  const selectedDuplicateApplicationIds = new Set();
  let selectedFilter = "all";
  let currentRecords = [];
  let visibleDuplicateRecords = [];
  let requestSequence = 0;
  let sortKey = null;
  let sortDirection = "asc";
  const sortCollator = new Intl.Collator(undefined, {
    numeric: true,
    sensitivity: "base",
  });

  function getSortValue(record, key) {
    if (key === "Status") {
      return record.status === "valid" ? "VALID" : "NEEDS REVIEW";
    }
    if (key === "Detected Issues") return record.issues.join(", ");
    const values = {
      "Sr.No.": record.sr_no,
      "Student Name": record.student_name,
      College: record.college_name,
      Location: record.location,
      Course: record.course,
      "Account (Masked)": record.account_masked,
      "IFSC Code": record.ifsc_code,
      Mobile: record.mobile_number,
    };
    return values[key] ?? "";
  }

  function updateSortIndicators() {
    document.querySelectorAll(".report-sort-button[data-sort-key]").forEach((button) => {
      const active = button.dataset.sortKey === sortKey;
      const header = button.closest("th");
      const icon = button.querySelector("i");
      header.setAttribute(
        "aria-sort",
        active ? (sortDirection === "asc" ? "ascending" : "descending") : "none"
      );
      icon.className = active
        ? (sortDirection === "asc" ? "bi bi-sort-up" : "bi bi-sort-down")
        : "bi bi-arrow-down-up";
    });
  }

  function sortRecords(records) {
    if (!sortKey) return records;
    return [...records].sort((left, right) => {
      const comparison = sortCollator.compare(
        String(getSortValue(left, sortKey) ?? ""),
        String(getSortValue(right, sortKey) ?? "")
      );
      return sortDirection === "asc" ? comparison : -comparison;
    });
  }

  function renderRecords(records) {
    records = sortRecords(records);
    visibleDuplicateRecords = selectedFilter === "duplicates" ? records : [];
    const visibleIds = new Set(visibleDuplicateRecords.map((record) => record.application_id));
    selectedDuplicateApplicationIds.forEach((applicationId) => {
      if (!visibleIds.has(applicationId)) selectedDuplicateApplicationIds.delete(applicationId);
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
        : record.awaiting_revalidation
          ? '<span class="text-warning small fw-semibold">Revalidation pending</span>'
          : '<span class="text-success small fw-semibold">No issues detected</span>';
      const valid = record.status === "valid";
      const revalidationReady = record.awaiting_revalidation && !record.issues.length;
      const actions = [
        ...(revalidationReady
          ? [`<button type="button" class="btn btn-outline-warning btn-sm" data-verification-action="revalidate" data-student-id="${record.student_id}" title="Revalidate record"><i class="bi bi-arrow-repeat"></i> Revalidate</button>`]
          : [
              ...(!record.awaiting_revalidation ? [`<a class="btn btn-outline-primary btn-sm" href="/students/${record.student_id}" title="View complete student information"><i class="bi bi-eye"></i> View</a>`] : []),
              `<button type="button" class="btn btn-outline-secondary btn-sm" data-verification-action="edit" data-student-id="${record.student_id}" title="Edit or correct record"><i class="bi bi-pencil-square"></i> Edit</button>`,
              ...(!valid ? [`<button type="button" class="btn btn-outline-warning btn-sm" data-verification-action="revalidate" data-student-id="${record.student_id}" title="Edit and resolve all issues before revalidating" disabled><i class="bi bi-arrow-repeat"></i> Revalidate</button>`] : []),
              ...(!record.awaiting_revalidation ? [`<button type="button" class="btn btn-outline-dark btn-sm" data-verification-action="history" data-student-id="${record.student_id}" title="View audit history"><i class="bi bi-clock-history"></i> History</button>`] : []),
            ]),
      ].join("");
      return `
        <tr>
          <td class="duplicate-select-column ${selectedFilter === "duplicates" ? "" : "d-none"} text-center">
            <input class="form-check-input duplicate-record-select" type="checkbox"
                   value="${record.application_id}"
                   ${selectedDuplicateApplicationIds.has(record.application_id) ? "checked" : ""}
                   aria-label="Select duplicate application ${escapeHtml(record.sr_no ?? record.application_id)} for ${escapeHtml(record.student_name)}">
          </td>
          <td class="text-muted">${escapeHtml(record.sr_no ?? "—")}</td>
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
            <div class="d-flex flex-wrap gap-1 verification-actions">${actions}</div>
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

    const visibleIds = new Set(
      visibleDuplicateRecords.map((record) => record.application_id)
    );
    const selectedCount = [...selectedDuplicateApplicationIds].filter((applicationId) =>
      visibleIds.has(applicationId)
    ).length;
    document.getElementById("selectedDuplicateCount").textContent =
      `${selectedCount} selected`;
    document.getElementById("btnMergeDuplicates").disabled =
      !duplicateMode || selectedCount < 2;
  }

  function updateRecordTotal(summary) {
    document.getElementById("verification-total-records").textContent = summary.total_audited;
  }

  function updateFilterCounts(counts) {
    Object.entries(counts).forEach(([key, count]) => {
      const badge = document.getElementById(`audit-count-${key}`);
      if (badge) badge.textContent = count;
    });
  }

  async function loadAudit(filter = selectedFilter) {
    if (filter !== selectedFilter) selectedDuplicateApplicationIds.clear();
    selectedFilter = filter;
    const sequence = ++requestSequence;
    currentRecords = [];
    visibleDuplicateRecords = [];
    syncDuplicateSelection();
    tableBody.innerHTML = '<tr><td colspan="12" class="text-center text-muted py-4">Loading student validation results…</td></tr>';
    try {
      const params = new URLSearchParams({ issue: filter });
      if (academicYear !== null) params.set("academic_year", academicYear);
      const payload = await apiFetch(`/api/verification-audit?${params}`);
      if (sequence !== requestSequence) return;
      updateRecordTotal(payload.summary);
      updateFilterCounts(payload.counts);
      currentRecords = payload.records;
      renderRecords(currentRecords);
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

  document.querySelectorAll(".report-sort-button[data-sort-key]").forEach((button) => {
    button.addEventListener("click", () => {
      if (sortKey === button.dataset.sortKey) {
        sortDirection = sortDirection === "asc" ? "desc" : "asc";
      } else {
        sortKey = button.dataset.sortKey;
        sortDirection = "asc";
      }
      updateSortIndicators();
      renderRecords(currentRecords);
    });
  });

  tableBody.addEventListener("change", (event) => {
    const checkbox = event.target.closest(".duplicate-record-select");
    if (!checkbox) return;
    const applicationId = Number(checkbox.value);
    if (checkbox.checked) {
      selectedDuplicateApplicationIds.add(applicationId);
    } else {
      selectedDuplicateApplicationIds.delete(applicationId);
    }
    syncDuplicateSelection();
  });

  document.getElementById("btnMergeDuplicates").addEventListener("click", async () => {
    const applicationIds = Array.from(selectedDuplicateApplicationIds);
    if (applicationIds.length < 2) return;
    if (!window.confirm(
      `Merge ${applicationIds.length} selected duplicate rows? The newest row will be kept.`
    )) return;

    const button = document.getElementById("btnMergeDuplicates");
    button.disabled = true;
    try {
      const query = academicYear === null
        ? ""
        : `?academic_year=${encodeURIComponent(academicYear)}`;
      const result = await apiFetch(`/api/verification-audit/duplicates/merge${query}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ application_ids: applicationIds }),
      });
      selectedDuplicateApplicationIds.clear();
      showToast(result.message, "success");
      await loadAudit("duplicates");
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
        const query = academicYear === null
          ? ""
          : `?academic_year=${encodeURIComponent(academicYear)}`;
        const result = await apiFetch(`/api/verification-audit/students/${studentId}/verify${query}`, {
          method: "POST",
        });
        showToast(result.message, "success");
        await loadAudit();
      } else if (action === "revalidate") {
        const query = academicYear === null
          ? ""
          : `?academic_year=${encodeURIComponent(academicYear)}`;
        const result = await apiFetch(`/api/verification-audit/students/${studentId}/revalidate${query}`, {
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
      const params = new URLSearchParams({ verification_context: selectedFilter });
      if (academicYear !== null) params.set("academic_year", academicYear);
      const result = await apiFetch(`/api/students/${studentId}?${params}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(updates),
      });
      editModal.hide();
      showToast(result.message, "success");
      await loadAudit();
    } catch (error) {
      showToast(error.message, "danger");
    } finally {
      saveButton.disabled = false;
    }
  });

  loadAudit();
})();
