/**
 * Dashboard controller: search/filtering, sorting, expandable 4-section details,
 * CSV/Excel upload & export, application editing, status/remarks updates, and document handling.
 */
(function () {
  const { escapeHtml, showToast, apiFetch, statusBadgeHtml, formatCurrency } = window.SSMS;

  const TABLE_COL_COUNT = 21;

  const state = {
    applications: [],
    expandedIds: new Set(),
    sortBy: "sr_no",
    sortDir: "asc",
    deleteTargetId: null,
    deleteImportedRecords: false,
    bulkDeleteSelected: false,
    selectedIds: new Set(),
  };

  const els = {
    tableBody: document.getElementById("applicationsTableBody"),
    resultCount: document.getElementById("resultCountBadge"),
    statTotal: document.getElementById("stat-total"),
    statApproved: document.getElementById("stat-approved"),
    statCorrectionRequired: document.getElementById("stat-correction-required"),
    statPending: document.getElementById("stat-pending"),
    statRejected: document.getElementById("stat-rejected"),
    filterForm: document.getElementById("searchFilterForm"),
    quickSearch: document.getElementById("tableQuickSearch"),
  };

  const modals = {
    newStudent: new bootstrap.Modal(document.getElementById("newStudentModal")),
    csv: new bootstrap.Modal(document.getElementById("uploadCsvModal")),
    app: new bootstrap.Modal(document.getElementById("applicationModal")),
    status: new bootstrap.Modal(document.getElementById("statusModal")),
    correctionRemarks: new bootstrap.Modal(document.getElementById("correctionRemarksModal")),
    uploadDoc: new bootstrap.Modal(document.getElementById("uploadDocModal")),
    docPreview: new bootstrap.Modal(document.getElementById("docPreviewModal")),
    deleteConfirm: new bootstrap.Modal(document.getElementById("deleteConfirmModal")),
  };

  const STANDARD_DOC_SLOTS = [
    "Aadhaar Document",
    "Income Certificate",
    "Community Certificate",
    "Bonafide Certificate",
    "Marksheet",
  ];

  function updateSummaryCards(stats) {
    if (!stats) return;
    els.statTotal.textContent = stats.total_applications ?? 0;
    els.statApproved.textContent = stats.approved_applications ?? 0;
    els.statCorrectionRequired.textContent = stats.correction_required_applications ?? 0;
    els.statPending.textContent = stats.pending_applications ?? 0;
    els.statRejected.textContent = stats.rejected_applications ?? 0;
  }

  function setAcademicYearFilter(year, makeDefault = false) {
    const select = document.getElementById("filterAcademicYear");
    const value = year || "";
    select.value = value;
    if (makeDefault) {
      select.dataset.defaultYear = value;
      [...select.options].forEach((option) => {
        option.defaultSelected = option.value === value;
      });
    }
  }

  function syncAcademicYearUrl() {
    const url = new URL(window.location.href);
    const academicYear = document.getElementById("filterAcademicYear").value;
    url.searchParams.set("academic_year", academicYear);
    window.history.replaceState({}, "", url);

    ["navDashboard", "navReports", "navVerification", "navDeletedRecords"].forEach((id) => {
      const link = document.getElementById(id);
      if (!link) return;
      const targetUrl = new URL(link.href);
      targetUrl.searchParams.set("academic_year", academicYear);
      link.href = targetUrl.toString();
    });
  }

  function updateAcademicYearOptions(years, preferredAcademicYear = null) {
    const select = document.getElementById("filterAcademicYear");
    const selectedYear = preferredAcademicYear ?? select.value;
    select.innerHTML = '<option value="">All Years</option>';
    (years || []).forEach((year) => {
      const option = document.createElement("option");
      option.value = year;
      option.textContent = year;
      select.appendChild(option);
    });
    if ([...select.options].some((option) => option.value === selectedYear)) {
      select.value = selectedYear;
    } else {
      select.value = select.dataset.defaultYear || "";
    }
  }

  async function refreshFilterDropdowns(preferredAcademicYear = null) {
    try {
      const data = await apiFetch("/api/filters/options");
      const deptSelect = document.getElementById("filterDepartment");
      const locSelect = document.getElementById("filterLocation");
      const collegeList = document.getElementById("collegeOptions");
      const scholarshipSelects = [
        { element: document.getElementById("nsScholarship"), placeholder: "Unassigned — assign later" },
        { element: document.getElementById("csvDefaultScholarship"), placeholder: "Unassigned — assign later" },
        { element: document.getElementById("formScholarshipId"), placeholder: "Unassigned" },
      ];

      const currentDept = deptSelect.value;
      deptSelect.innerHTML = '<option value="">All Departments</option>';
      (data.departments || []).forEach((d) => {
        const opt = document.createElement("option");
        opt.value = d;
        opt.textContent = d;
        deptSelect.appendChild(opt);
      });
      deptSelect.value = currentDept;

      if (locSelect) {
        const currentLoc = locSelect.value;
        locSelect.innerHTML = '<option value="">All Locations</option>';
        (data.locations || []).forEach((loc) => {
          const opt = document.createElement("option");
          opt.value = loc;
          opt.textContent = loc;
          locSelect.appendChild(opt);
        });
        locSelect.value = currentLoc;
      }

      if (collegeList) {
        collegeList.innerHTML = "";
        (data.colleges || []).forEach((col) => {
          const opt = document.createElement("option");
          opt.value = col;
          collegeList.appendChild(opt);
        });
      }

      updateAcademicYearOptions(data.academic_years, preferredAcademicYear);

      scholarshipSelects.forEach(({ element, placeholder }) => {
        if (!element) return;
        const currentValue = element.value;
        element.innerHTML = placeholder
          ? `<option value="">${escapeHtml(placeholder)}</option>`
          : "";
        (data.scholarships || []).forEach((scholarship) => {
          const option = document.createElement("option");
          option.value = scholarship.scholarship_id;
          option.textContent = scholarship.scholarship_name;
          element.appendChild(option);
        });
        if ([...element.options].some((option) => option.value === currentValue)) {
          element.value = currentValue;
        }
      });
    } catch (_) {
      // Non-critical dropdown refresh failure
    }
  }

  function buildQueryParams() {
    const params = new URLSearchParams();
    const fields = {
      student_name: document.getElementById("filterStudentName").value.trim(),
      account_no: document.getElementById("filterAccountNo").value.trim(),
      mobile_number: document.getElementById("filterMobileNumber").value.trim(),
      college_name: document.getElementById("filterCollegeName").value.trim(),
      location: document.getElementById("filterLocation").value,
      course: document.getElementById("filterCourse").value.trim(),
      current_year: document.getElementById("filterCurrentYear").value.trim(),
      community: document.getElementById("filterCommunity").value.trim(),
      department: document.getElementById("filterDepartment").value,
      academic_year: document.getElementById("filterAcademicYear").value,
      status: document.getElementById("filterStatus").value,
      quick_search: els.quickSearch.value.trim(),
      sort_by: state.sortBy,
      sort_dir: state.sortDir,
    };

    Object.entries(fields).forEach(([k, v]) => {
      if (v) params.set(k, v);
    });
    return params.toString();
  }

  async function fetchApplications() {
    try {
      const qs = buildQueryParams();
      const data = await apiFetch(`/api/applications?${qs}`);
      state.applications = data.applications || [];
      updateSummaryCards(data.stats);
      renderTable();
    } catch (err) {
      els.tableBody.innerHTML = `
        <tr>
          <td colspan="${TABLE_COL_COUNT}" class="text-center py-4 text-danger">
            <i class="bi bi-exclamation-circle me-1"></i> ${escapeHtml(err.message)}
          </td>
        </tr>
      `;
      showToast(err.message, "danger");
    }
  }

  function openCorrectionRemarksModal(appId) {
    const app = findApplication(appId);
    if (!app) return;

    document.getElementById("correctionRemarksApplicationId").value = appId;
    document.getElementById("correctionRemarksApplicationLabel").textContent =
      `${app.formatted_application_id} — ${app.student?.student_name || "Unknown Student"}`;
    document.getElementById("correctionRemarks").value = app.approval_remarks || "";
    document.getElementById("correctionRemarksError").classList.add("d-none");
    modals.correctionRemarks.show();
  }

  async function saveApprovalAction(appId, action, remarks = "") {
    const payload = { action };
    if (action === "reject") payload.rejection_reason = remarks;
    if (action === "request_correction") payload.admin_remarks = remarks;

    const data = await apiFetch(`/api/applications/${appId}/approval`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (action === "request_correction") modals.correctionRemarks.hide();
    showToast(data.message, "success");
    await fetchApplications();
  }

  function applicationStatusHtml(app) {
    const remarks = app.application_status === "Correction Required"
      ? app.approval_remarks || app.admin_remarks
      : "";
    return `
      <div class="d-flex flex-column align-items-center gap-1">
        ${statusBadgeHtml(app.application_status)}
        ${remarks ? `<span class="small text-muted correction-status-remarks">${escapeHtml(remarks)}</span>` : ""}
      </div>
    `;
  }

  function buildDocumentSectionHtml(app) {
    const docs = app.documents || [];
    const byName = new Map();
    const extraDocs = [];

    docs.forEach((doc) => {
      if (STANDARD_DOC_SLOTS.includes(doc.document_name) && !byName.has(doc.document_name)) {
        byName.set(doc.document_name, doc);
      } else {
        extraDocs.push(doc);
      }
    });

    const rows = [];
    STANDARD_DOC_SLOTS.forEach((slotName) => {
      const doc = byName.get(slotName);
      if (doc) {
        rows.push(renderUploadedDocRow(doc));
      } else {
        rows.push(`
          <div class="doc-item-row bg-white text-muted">
            <div class="small"><i class="bi bi-file-earmark me-1"></i> ${escapeHtml(slotName)}</div>
            <span class="badge bg-light text-secondary border">Not Uploaded</span>
          </div>
        `);
      }
    });

    extraDocs.forEach((doc) => {
      rows.push(renderUploadedDocRow(doc));
    });

    return rows.join("");
  }

  function renderUploadedDocRow(doc) {
    return `
      <div class="doc-item-row">
        <div class="small fw-semibold text-dark text-truncate" title="${escapeHtml(doc.document_name)}">
          <i class="bi bi-file-earmark-check-fill text-success me-1"></i> ${escapeHtml(doc.document_name)}
          <span class="text-muted fw-normal ms-1">(${escapeHtml(doc.upload_date || "")})</span>
        </div>
        <div class="d-flex gap-1 flex-shrink-0">
          <button type="button" class="btn btn-outline-primary btn-sm py-0 px-2 btn-view-doc"
                  data-doc-id="${doc.document_id}" data-doc-name="${escapeHtml(doc.document_name)}" title="View Document">
            <i class="bi bi-eye"></i> View
          </button>
          <a href="/documents/${doc.document_id}/download" class="btn btn-outline-success btn-sm py-0 px-2" title="Download Document">
            <i class="bi bi-download"></i> Download
          </a>
        </div>
      </div>
    `;
  }

  function buildDetailRowHtml(app) {
    const st = app.student || {};
    const sch = app.scholarship || {};
    const photoUrl = st.photo_path
      ? `/uploads/${escapeHtml(st.photo_path)}`
      : "/static/images/default-avatar.svg";

    return `
      <tr class="detail-row" data-detail-for="${app.application_id}">
        <td colspan="${TABLE_COL_COUNT}">
          <div class="detail-container">
            <div class="row g-3">
              <!-- A. Personal Information -->
              <div class="col-lg-6">
                <div class="detail-section-card">
                  <div class="detail-section-title">
                    <span><i class="bi bi-person-lines-fill me-1"></i> A. Personal Information</span>
                  </div>
                  <div class="detail-section-body d-flex flex-column flex-sm-row gap-3">
                    <div class="text-center flex-shrink-0">
                      <img src="${photoUrl}" alt="${escapeHtml(st.student_name)}" class="student-photo-box" onerror="this.src='/static/images/default-avatar.svg'">
                    </div>
                    <div class="flex-grow-1">
                      <div class="detail-kv"><span class="detail-key">Register Number</span><span class="detail-val">${escapeHtml(st.register_number || "-")}</span></div>
                      <div class="detail-kv"><span class="detail-key">Date of Birth</span><span class="detail-val">${escapeHtml(st.date_of_birth || "-")}</span></div>
                      <div class="detail-kv"><span class="detail-key">Gender</span><span class="detail-val">${escapeHtml(st.gender || "-")}</span></div>
                      <div class="detail-kv"><span class="detail-key">Email Address</span><span class="detail-val">${escapeHtml(st.email || "-")}</span></div>
                      <div class="detail-kv"><span class="detail-key">Residential Address</span><span class="detail-val">${escapeHtml(st.address || "-")}</span></div>
                      <div class="detail-kv"><span class="detail-key">Total Applications</span><span class="detail-val">${escapeHtml(st.application_count ?? 0)}</span></div>
                    </div>
                  </div>
                </div>
              </div>

              <!-- B. Academic Information -->
              <div class="col-lg-6">
                <div class="detail-section-card">
                  <div class="detail-section-title">
                    <span><i class="bi bi-book-half me-1"></i> B. Academic Information</span>
                  </div>
                  <div class="detail-section-body">
                    <div class="detail-kv"><span class="detail-key">Department</span><span class="detail-val">${escapeHtml(st.department || "-")}</span></div>
                  </div>
                </div>
              </div>

              <!-- C. Scholarship & Bank Information -->
              <div class="col-lg-6">
                <div class="detail-section-card">
                  <div class="detail-section-title accent-red">
                    <span><i class="bi bi-award-fill me-1"></i> C. Scholarship &amp; Bank Information</span>
                    <div class="d-flex gap-1">
                      ${app.application_status !== "Approved" ? `<button type="button" class="btn btn-success btn-sm py-0 px-2 btn-quick-status" data-id="${app.application_id}" data-status="Approved">Approve</button>` : ""}
                      ${app.application_status !== "Rejected" ? `<button type="button" class="btn btn-danger btn-sm py-0 px-2 btn-quick-status" data-id="${app.application_id}" data-status="Rejected">Reject</button>` : ""}
                      <button type="button" class="btn btn-outline-primary btn-sm py-0 px-2 btn-open-status" data-id="${app.application_id}">Remarks</button>
                    </div>
                  </div>
                  <div class="detail-section-body">
                    <div class="detail-kv"><span class="detail-key">Application ID</span><span class="detail-val fw-bold">APP-${String(app.application_id).padStart(4, "0")}</span></div>
                    <div class="detail-kv"><span class="detail-key">Sr.No.</span><span class="detail-val">${escapeHtml(app.sr_no ?? "-")}</span></div>
                    <div class="detail-kv"><span class="detail-key">Scholarship Name</span><span class="detail-val fw-semibold">${escapeHtml(sch.scholarship_name || "Unassigned")}</span></div>
                    <div class="detail-kv"><span class="detail-key">Academic Year</span><span class="detail-val">${escapeHtml(app.academic_year)}</span></div>
                    <div class="detail-kv"><span class="detail-key">Application Date</span><span class="detail-val">${escapeHtml(app.application_date)}</span></div>
                    <div class="detail-kv"><span class="detail-key">Scholarship Amount</span><span class="detail-val">${formatCurrency(app.scholarship_amount)}</span></div>
                    <div class="detail-kv"><span class="detail-key">Application Status</span><span class="detail-val">${applicationStatusHtml(app)}</span></div>
                    <div class="detail-kv"><span class="detail-key">Admin Remarks</span><span class="detail-val">${escapeHtml(app.admin_remarks || "No remarks recorded.")}</span></div>
                  </div>
                </div>
              </div>

              <!-- D. Document Information -->
              <div class="col-lg-6">
                <div class="detail-section-card">
                  <div class="detail-section-title accent-red">
                    <span><i class="bi bi-folder2-open me-1"></i> D. Document Information</span>
                    <button type="button" class="btn btn-ssms-blue btn-sm py-0 px-2 btn-open-upload" data-id="${app.application_id}">
                      <i class="bi bi-upload me-1"></i> Upload
                    </button>
                  </div>
                  <div class="detail-section-body">
                    ${buildDocumentSectionHtml(app)}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </td>
      </tr>
    `;
  }

  function renderTable() {
    const count = state.applications.length;
    els.resultCount.textContent = `${count} Record${count === 1 ? "" : "s"}`;
    const visibleIds = state.applications.map((app) => app.application_id);
    visibleIds.forEach((id) => {
      if (!state.applications.some((app) => app.application_id === id)) {
        state.selectedIds.delete(id);
      }
    });
    syncBulkSelectionControls();

    if (count === 0) {
      const selectAll = document.getElementById("selectAllApplications");
      if (selectAll) {
        selectAll.checked = false;
        selectAll.indeterminate = false;
      }
      els.tableBody.innerHTML = `
        <tr>
          <td colspan="${TABLE_COL_COUNT}" class="text-center py-4 text-muted">
            <i class="bi bi-inbox fs-4 d-block mb-1"></i>
            No scholarship applications match the current search/filter criteria.
          </td>
        </tr>
      `;
      return;
    }

    const htmlParts = [];
    state.applications.forEach((app, idx) => {
      const st = app.student || {};
      const isExpanded = state.expandedIds.has(app.application_id);
      const toggleTitle = isExpanded ? "Collapse student details" : "Expand student details";
      const srNo = app.sr_no ?? idx + 1;

      htmlParts.push(`
        <tr class="student-row ${isExpanded ? "is-expanded" : ""}" data-app-id="${app.application_id}">
          <td class="text-center">
            <input class="form-check-input application-select" type="checkbox"
                   value="${app.application_id}"
                   ${state.selectedIds.has(app.application_id) ? "checked" : ""}
                   aria-label="Select ${escapeHtml(st.student_name)}">
          </td>
          <td class="text-center">
            <button type="button" class="btn btn-outline-primary btn-sm btn-toggle-expand" data-id="${app.application_id}" title="${toggleTitle}" aria-label="${toggleTitle}" aria-expanded="${isExpanded}">
              <i class="bi ${isExpanded ? "bi-eye-slash-fill" : "bi-eye-fill"}" aria-hidden="true"></i>
            </button>
          </td>
          <td class="fw-bold text-primary text-center">${escapeHtml(srNo)}</td>
          <td>${escapeHtml(st.location || "-")}</td>
          <td>${escapeHtml(st.college_name || "-")}</td>
          <td class="fw-semibold">${escapeHtml(st.student_name)}</td>
          <td>${escapeHtml(st.course || st.degree || "-")}</td>
          <td>${escapeHtml(st.current_year || "-")}</td>
          <td>${escapeHtml(st.community || "-")}</td>
          <td class="text-center">${escapeHtml(st.community_certificate_attached || "No")}</td>
          <td>${escapeHtml(st.income || "-")}</td>
          <td class="text-center">${escapeHtml(st.income_certificate_attached || "No")}</td>
          <td class="fw-semibold text-center">${escapeHtml(app.display_percentage_grade || app.percentage_grade || app.cgpa || "-")}</td>
          <td>${escapeHtml(st.bank_name || "-")}</td>
          <td>${escapeHtml(st.bank_branch || "-")}</td>
          <td>${escapeHtml(st.account_no || "-")}</td>
          <td>${escapeHtml(st.ifsc_code || "-")}</td>
          <td>${escapeHtml(st.mobile_number || "-")}</td>
          <td class="text-center">${applicationStatusHtml(app)}</td>
          <td class="text-center">
            <div class="d-flex flex-wrap justify-content-center gap-1">
              ${app.application_status !== "Approved" ? `<button type="button" class="btn btn-success btn-sm btn-approval-action" data-id="${app.application_id}" data-action="approve">Approve</button>` : ""}
              ${app.application_status !== "Rejected" ? `<button type="button" class="btn btn-danger btn-sm btn-approval-action" data-id="${app.application_id}" data-action="reject">Reject</button>` : ""}
              <button type="button" class="btn btn-warning btn-sm btn-approval-action" data-id="${app.application_id}" data-action="request_correction">Request Correction</button>
            </div>
          </td>
          <td class="text-center">
            <div class="btn-group btn-group-sm" role="group">
              <a href="/applications/${app.application_id}" class="btn btn-outline-primary" title="View Complete Details">
                <i class="bi bi-eye-fill"></i> View
              </a>
              <button type="button" class="btn btn-outline-secondary btn-edit-app" data-id="${app.application_id}" title="Edit Record">
                <i class="bi bi-pencil-square"></i> Edit
              </button>
              <button type="button" class="btn btn-outline-danger btn-delete-app" data-id="${app.application_id}" data-label="${escapeHtml(st.student_name)}" title="Delete Record">
                <i class="bi bi-trash-fill"></i> Delete
              </button>
            </div>
          </td>
        </tr>
      `);

      if (isExpanded) {
        htmlParts.push(buildDetailRowHtml(app));
      }
    });

    els.tableBody.innerHTML = htmlParts.join("");
  }

  function syncBulkSelectionControls() {
    const count = state.selectedIds.size;
    const selectedCount = document.getElementById("selectedApplicationCount");
    const deleteButton = document.getElementById("btnDeleteSelected");
    const selectAll = document.getElementById("selectAllApplications");

    selectedCount.textContent = `${count} selected`;
    deleteButton.disabled = count === 0;

    if (selectAll) {
      const visibleSelectedCount = state.applications.filter((app) =>
        state.selectedIds.has(app.application_id)
      ).length;
      selectAll.checked =
        state.applications.length > 0 &&
        visibleSelectedCount === state.applications.length;
      selectAll.indeterminate =
        visibleSelectedCount > 0 && visibleSelectedCount < state.applications.length;
    }
  }

  function openBulkDeleteModal() {
    const count = state.selectedIds.size;
    if (count === 0) return;

    state.bulkDeleteSelected = true;
    state.deleteTargetId = null;
    state.deleteImportedRecords = false;
    const confirmButton = document.getElementById("btnConfirmDelete");
    confirmButton.className = "btn btn-danger btn-sm px-3";
    document.getElementById("deleteConfirmText").textContent =
      `Move ${count} selected application record${count === 1 ? "" : "s"} to Deleted Records?`;
    confirmButton.textContent = "Delete Selected";
    modals.deleteConfirm.show();
  }

  function findApplication(id) {
    return state.applications.find((a) => a.application_id === Number(id));
  }

  function openEditModal(appId) {
    const app = findApplication(appId);
    if (!app) return;
    const st = app.student || {};

    document.getElementById("applicationForm").reset();
    document.getElementById("appFormErrors").classList.add("d-none");
    document.getElementById("editApplicationId").value = app.application_id;
    document.getElementById("applicationModalLabel").textContent = `Edit Record: ${st.student_name}`;

    document.getElementById("formSrNo").value = app.sr_no ?? "";
    document.getElementById("formStudentName").value = st.student_name || "";
    document.getElementById("formLocation").value = st.location || "";
    document.getElementById("formMobile").value = st.mobile_number || "";
    document.getElementById("formCollegeName").value = st.college_name || "";
    document.getElementById("formCourse").value = st.course || st.degree || "";
    document.getElementById("formCurrentYear").value = st.current_year || "";
    document.getElementById("formCgpa").value = app.percentage_grade || app.cgpa || "";
    document.getElementById("formCommunity").value = st.community || "";
    document.getElementById("formCommunityCert").value = st.community_certificate_attached || "";
    document.getElementById("formIncome").value = st.income || "";
    document.getElementById("formIncomeCert").value = st.income_certificate_attached || "";
    document.getElementById("formBankName").value = st.bank_name || "";
    document.getElementById("formBankBranch").value = st.bank_branch || "";
    document.getElementById("formAccountNo").value = st.account_no || "";
    document.getElementById("formIfscCode").value = st.ifsc_code || "";
    document.getElementById("formRegisterNumber").value = st.register_number || "";
    document.getElementById("formDob").value = st.date_of_birth || "";
    document.getElementById("formGender").value = st.gender || "";
    document.getElementById("formEmail").value = st.email || "";
    document.getElementById("formDepartment").value = st.department || "";
    document.getElementById("formAddress").value = st.address || "";

    document.getElementById("formScholarshipId").value = app.scholarship_id || "";
    document.getElementById("formAcademicYear").value = app.academic_year || "";
    document.getElementById("formApplicationDate").value = app.application_date || "";
    document.getElementById("formAmount").value = app.scholarship_amount ?? "";
    document.getElementById("formStatus").value = app.application_status || "Pending";
    document.getElementById("formRemarks").value = app.admin_remarks || "";

    modals.app.show();
  }

  function syncManualRejectVisibility() {
    const isRejected = document.getElementById("statusSelect").value === "Rejected";
    const group = document.getElementById("manualRejectConfirmGroup");
    const cb = document.getElementById("manualRejectConfirmCheckbox");
    group.classList.toggle("d-none", !isRejected);
    if (!isRejected) cb.checked = false;
  }

  function openStatusModal(appId, forcedStatus = null) {
    const app = findApplication(appId);
    if (!app) return;
    const st = app.student || {};
    document.getElementById("statusAppId").value = app.application_id;
    document.getElementById("statusStudentBanner").innerHTML = `
      <strong>${escapeHtml(st.student_name)}</strong> (${escapeHtml(st.mobile_number)})
    `;
    document.getElementById("statusSelect").value = forcedStatus || app.application_status || "Pending";
    document.getElementById("statusRemarks").value = app.admin_remarks || "";
    document.getElementById("manualRejectConfirmCheckbox").checked = false;
    syncManualRejectVisibility();
    modals.status.show();
  }

  async function quickUpdateStatus(appId, newStatus) {
    const app = findApplication(appId);
    if (!app) return;
    if (newStatus === "Rejected") {
      openStatusModal(appId, "Rejected");
      return;
    }
    try {
      const data = await apiFetch(`/api/applications/${appId}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          application_status: newStatus,
          admin_remarks: app.admin_remarks || (newStatus === "Approved" ? "Approved by administrator." : ""),
        }),
      });
      showToast(data.message, "success");
      await fetchApplications();
    } catch (err) {
      showToast(err.message, "danger");
    }
  }

  // Event Listeners
  els.filterForm.addEventListener("submit", (e) => {
    e.preventDefault();
    syncAcademicYearUrl();
    fetchApplications();
  });

  document.getElementById("filterAcademicYear").addEventListener("change", () => {
    syncAcademicYearUrl();
    fetchApplications();
  });

  document.getElementById("btnReset").addEventListener("click", () => {
    els.filterForm.reset();
    setAcademicYearFilter(
      document.getElementById("filterAcademicYear").dataset.defaultYear
    );
    els.quickSearch.value = "";
    syncAcademicYearUrl();
    fetchApplications();
  });

  document.querySelectorAll(".stat-card[data-status]").forEach((card) => {
    const showStatusApplications = () => {
      const selectedAcademicYear =
        document.getElementById("filterAcademicYear").value;
      els.filterForm.reset();
      setAcademicYearFilter(selectedAcademicYear);
      els.quickSearch.value = "";
      document.getElementById("filterStatus").value = card.dataset.status;
      syncAcademicYearUrl();
      fetchApplications();

      document.getElementById("applicationsTable").scrollIntoView({
        behavior: "smooth",
        block: "start",
      });
    };

    card.addEventListener("click", showStatusApplications);
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        showStatusApplications();
      }
    });
  });

  let quickTimer = null;
  els.quickSearch.addEventListener("input", () => {
    clearTimeout(quickTimer);
    quickTimer = setTimeout(() => fetchApplications(), 250);
  });

  document.getElementById("selectAllApplications").addEventListener("change", (event) => {
    if (event.target.checked) {
      state.applications.forEach((app) => state.selectedIds.add(app.application_id));
    } else {
      state.applications.forEach((app) => state.selectedIds.delete(app.application_id));
    }
    renderTable();
  });

  els.tableBody.addEventListener("change", (event) => {
    const checkbox = event.target.closest(".application-select");
    if (!checkbox) return;
    const applicationId = Number(checkbox.value);
    if (checkbox.checked) {
      state.selectedIds.add(applicationId);
    } else {
      state.selectedIds.delete(applicationId);
    }
    syncBulkSelectionControls();
  });

  document.getElementById("btnDeleteSelected").addEventListener("click", () => {
    openBulkDeleteModal();
  });

  document.querySelectorAll("#applicationsTable thead th.sortable").forEach((th) => {
    th.addEventListener("click", () => {
      const col = th.getAttribute("data-sort");
      if (state.sortBy === col) {
        state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      } else {
        state.sortBy = col;
        state.sortDir = "asc";
      }
      fetchApplications();
    });
  });

  document.getElementById("btnOpenNewStudentModal").addEventListener("click", async () => {
    await refreshFilterDropdowns();
    document.getElementById("newStudentForm").reset();
    document.getElementById("newStudentErrors").classList.add("d-none");
    modals.newStudent.show();
  });

  document.getElementById("newStudentForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("newStudentErrors");
    errBox.classList.add("d-none");
    const formData = new FormData(e.target);
    formData.set("student_mode", "new");

    try {
      const data = await apiFetch("/api/applications", {
        method: "POST",
        body: formData,
      });
      modals.newStudent.hide();
      showToast(data.message, "success");
      await refreshFilterDropdowns();
      await fetchApplications();
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("d-none");
    }
  });

  document.getElementById("btnOpenCsvModal").addEventListener("click", async () => {
    await refreshFilterDropdowns();
    document.getElementById("uploadCsvForm").reset();
    document.getElementById("csvUploadAlert").classList.add("d-none");
    updateCsvAcademicYearFromFilename();
    modals.csv.show();
  });

  function updateCsvAcademicYearFromFilename() {
    const fileInput = document.getElementById("csvFileInput");
    const academicYearInput = document.getElementById("csvAcademicYear");
    const preview = document.getElementById("csvYearPreview");
    const uploadButton = document.getElementById("btnUploadCsv");
    const alertBox = document.getElementById("csvUploadAlert");
    const file = fileInput.files[0];

    academicYearInput.value = "";
    uploadButton.disabled = true;
    if (!file) {
      preview.textContent = "Upload a file named filename_YYYY.csv to detect its year.";
      return null;
    }

    const match = file.name.match(/^.+_(\d{4})\.(?:csv|xlsx)$/i);
    if (!match) {
      preview.textContent = "Academic year could not be extracted from this filename.";
      alertBox.textContent =
        "Use a filename ending in _YYYY.csv or _YYYY.xlsx, for example scholarship_2026.csv.";
      alertBox.classList.remove("d-none");
      return null;
    }

    const extractedYear = match[1];
    academicYearInput.value = extractedYear;
    preview.textContent =
      `Academic year ${extractedYear} was extracted from ${file.name}. All imported rows will use this year.`;
    uploadButton.disabled = false;
    alertBox.classList.add("d-none");
    return extractedYear;
  }

  document
    .getElementById("csvFileInput")
    .addEventListener("change", updateCsvAcademicYearFromFilename);

  document.getElementById("btnExportExcel").addEventListener("click", () => {
    const qs = buildQueryParams();
    window.location.href = `/api/applications/export-excel?${qs}`;
  });

  async function refreshLatestImportAction() {
    const button = document.getElementById("btnDeleteImportedRecords");
    try {
      const data = await apiFetch("/api/applications/latest-import");
      button.disabled = data.count === 0;
      button.setAttribute("data-count", String(data.count));
    } catch (err) {
      button.disabled = true;
    }
  }

  document.getElementById("btnDeleteImportedRecords").addEventListener("click", (e) => {
    const count = Number(e.currentTarget.getAttribute("data-count") || 0);
    state.deleteTargetId = null;
    state.bulkDeleteSelected = false;
    state.deleteImportedRecords = true;
    document.getElementById("deleteConfirmText").textContent =
      `Move all ${count} application record${count === 1 ? "" : "s"} from the most recently uploaded CSV/Excel file to Deleted Records?`;
    document.getElementById("btnConfirmDelete").textContent = "Delete Imported Records";
    modals.deleteConfirm.show();
  });

  document.getElementById("uploadCsvForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const alertBox = document.getElementById("csvUploadAlert");
    alertBox.classList.add("d-none");
    const extractedYear = updateCsvAcademicYearFromFilename();
    if (!extractedYear) {
      alertBox.classList.remove("d-none");
      return;
    }
    const formData = new FormData(e.target);
    formData.set("academic_year", extractedYear);

    try {
      const data = await apiFetch("/api/applications/upload-csv", {
        method: "POST",
        body: formData,
      });
      modals.csv.hide();
      showToast(data.message, "success");
      await refreshFilterDropdowns(data.academic_year);
      updateAcademicYearOptions(data.academic_years, data.academic_year);
      setAcademicYearFilter(data.academic_year, true);
      els.filterForm.reset();
      els.quickSearch.value = "";
      setAcademicYearFilter(data.academic_year);
      syncAcademicYearUrl();
      await fetchApplications();
      await refreshLatestImportAction();
    } catch (err) {
      alertBox.textContent = err.message;
      alertBox.classList.remove("d-none");
    }
  });

  els.tableBody.addEventListener("click", async (e) => {
    const toggleBtn = e.target.closest(".btn-toggle-expand");
    if (toggleBtn) {
      const id = Number(toggleBtn.getAttribute("data-id"));
      if (state.expandedIds.has(id)) {
        state.expandedIds.delete(id);
      } else {
        state.expandedIds.add(id);
      }
      renderTable();
      return;
    }

    const approvalActionButton = e.target.closest(".btn-approval-action");
    if (approvalActionButton) {
      const appId = approvalActionButton.getAttribute("data-id");
      const action = approvalActionButton.getAttribute("data-action");
      const app = findApplication(appId);
      if (!app) return;
      if (action === "request_correction") {
        openCorrectionRemarksModal(appId);
        return;
      }
      if (action === "approve" && !window.confirm(`Approve ${app.formatted_application_id}?`)) return;
      try {
        await saveApprovalAction(appId, action);
      } catch (err) {
        showToast(err.message, "danger");
      }
      return;
    }

    const editBtn = e.target.closest(".btn-edit-app");
    if (editBtn) {
      openEditModal(editBtn.getAttribute("data-id"));
      return;
    }

    const deleteBtn = e.target.closest(".btn-delete-app");
    if (deleteBtn) {
      state.deleteTargetId = deleteBtn.getAttribute("data-id");
      state.bulkDeleteSelected = false;
      state.deleteImportedRecords = false;
      const label = deleteBtn.getAttribute("data-label");
      document.getElementById("deleteConfirmText").textContent =
        `Move the application record for ${label} to Deleted Records?`;
      document.getElementById("btnConfirmDelete").textContent = "Delete Record";
      modals.deleteConfirm.show();
      return;
    }

    const statusModalBtn = e.target.closest(".btn-open-status");
    if (statusModalBtn) {
      openStatusModal(statusModalBtn.getAttribute("data-id"));
      return;
    }

    const quickStatusBtn = e.target.closest(".btn-quick-status");
    if (quickStatusBtn) {
      quickUpdateStatus(
        quickStatusBtn.getAttribute("data-id"),
        quickStatusBtn.getAttribute("data-status")
      );
      return;
    }

    const uploadBtn = e.target.closest(".btn-open-upload");
    if (uploadBtn) {
      document.getElementById("uploadDocForm").reset();
      document.getElementById("uploadDocAppId").value = uploadBtn.getAttribute("data-id");
      modals.uploadDoc.show();
      return;
    }

    const viewDocBtn = e.target.closest(".btn-view-doc");
    if (viewDocBtn) {
      const docId = viewDocBtn.getAttribute("data-doc-id");
      const docName = viewDocBtn.getAttribute("data-doc-name");
      document.getElementById("docPreviewTitle").textContent = docName || "Document Preview";
      document.getElementById("docPreviewFrame").src = `/documents/${docId}/view`;
      document.getElementById("docPreviewDownloadBtn").href = `/documents/${docId}/download`;
      modals.docPreview.show();
    }
  });

  document.getElementById("correctionRemarksForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const appId = document.getElementById("correctionRemarksApplicationId").value;
    const remarks = document.getElementById("correctionRemarks").value.trim();
    const errorBox = document.getElementById("correctionRemarksError");
    const submitButton = document.getElementById("btnSubmitCorrectionRemarks");
    errorBox.classList.add("d-none");
    submitButton.disabled = true;
    try {
      await saveApprovalAction(appId, "request_correction", remarks);
    } catch (err) {
      errorBox.textContent = err.message;
      errorBox.classList.remove("d-none");
    } finally {
      submitButton.disabled = false;
    }
  });

  document.getElementById("applicationForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("appFormErrors");
    errBox.classList.add("d-none");

    const editId = document.getElementById("editApplicationId").value;
    if (!editId) return;
    const formData = new FormData(e.target);

    if (formData.get("application_status") === "Rejected") {
      const existingApp = findApplication(editId);
      if (!existingApp || existingApp.application_status !== "Rejected") {
        if (!confirm("Manual permission required: confirm rejecting this application?")) {
          return;
        }
      }
      formData.set("manual_reject_confirmed", "true");
    }

    try {
      const data = await apiFetch(`/api/applications/${editId}`, {
        method: "PUT",
        body: formData,
      });
      modals.app.hide();
      showToast(data.message, "success");
      await refreshFilterDropdowns();
      await fetchApplications();
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("d-none");
    }
  });

  document.getElementById("statusSelect").addEventListener("change", syncManualRejectVisibility);

  document.getElementById("statusForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const appId = document.getElementById("statusAppId").value;
    const status = document.getElementById("statusSelect").value;
    const remarks = document.getElementById("statusRemarks").value.trim();
    const manualRejectConfirmed = document.getElementById("manualRejectConfirmCheckbox").checked;

    if (status === "Rejected" && !manualRejectConfirmed) {
      showToast("Manual permission is required: please check the confirmation box to reject.", "warning");
      return;
    }

    try {
      const data = await apiFetch(`/api/applications/${appId}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          application_status: status,
          admin_remarks: remarks,
          manual_reject_confirmed: manualRejectConfirmed,
        }),
      });
      modals.status.hide();
      showToast(data.message, "success");
      await fetchApplications();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("uploadDocForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const appId = document.getElementById("uploadDocAppId").value;
    const formData = new FormData(e.target);

    try {
      const data = await apiFetch(`/api/applications/${appId}/documents`, {
        method: "POST",
        body: formData,
      });
      modals.uploadDoc.hide();
      showToast(data.message, "success");
      await fetchApplications();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("btnConfirmDelete").addEventListener("click", async () => {
    if (state.bulkDeleteSelected) {
      try {
        const data = await apiFetch("/api/applications/bulk", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            action: "delete",
            application_ids: Array.from(state.selectedIds),
          }),
        });
        state.selectedIds.clear();
        state.bulkDeleteSelected = false;
        modals.deleteConfirm.hide();
        const confirmButton = document.getElementById("btnConfirmDelete");
        confirmButton.className = "btn btn-danger btn-sm px-3";
        confirmButton.textContent = "Delete Record";
        showToast(data.message, "success");
        await refreshFilterDropdowns();
        await fetchApplications();
      } catch (err) {
        showToast(err.message, "danger");
      }
      return;
    }

    if (state.deleteImportedRecords) {
      try {
        const data = await apiFetch("/api/applications/latest-import", {
          method: "DELETE",
        });
        state.deleteImportedRecords = false;
        modals.deleteConfirm.hide();
        document.getElementById("btnConfirmDelete").textContent = "Delete Record";
        document.getElementById("btnDeleteImportedRecords").disabled = true;
        showToast(data.message, "success");
        await refreshFilterDropdowns();
        await fetchApplications();
      } catch (err) {
        showToast(err.message, "danger");
      }
      return;
    }

    if (!state.deleteTargetId) return;
    try {
      const data = await apiFetch(`/api/applications/${state.deleteTargetId}`, {
        method: "DELETE",
      });
      state.expandedIds.delete(Number(state.deleteTargetId));
      state.deleteTargetId = null;
      modals.deleteConfirm.hide();
      showToast(data.message, "success");
      await fetchApplications();
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  document.getElementById("docPreviewModal").addEventListener("hidden.bs.modal", () => {
    document.getElementById("docPreviewFrame").src = "";
  });

  // Initial load
  refreshLatestImportAction();
  fetchApplications();
})();
