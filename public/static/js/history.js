(function () {
  const { escapeHtml, showToast, apiFetch, statusBadgeHtml } = window.SSMS;
  const yearSelect = document.getElementById("historyAcademicYear");
  const adminSelect = document.getElementById("historyAdminFilter");

  const recentMonthSection = document.getElementById("section-recent-month");
  const recentMonthTableBody = document.getElementById("recentMonthTableBody");
  const deletedTableBody = document.getElementById("deletedApplicationsTableBody");
  const deletedActivityTableBody = document.getElementById("deletedActivityTableBody");
  const editedTableBody = document.getElementById("editedRecordsTableBody");
  const duplicatesTableBody = document.getElementById("duplicatesHistoryTableBody");
  const needsReviewTableBody = document.getElementById("needsReviewHistoryTableBody");
  const sectionElements = {
    deleted_records: document.getElementById("section-deleted-records"),
    edited_records: document.getElementById("section-edited-records"),
    duplicates: document.getElementById("section-duplicates"),
    needs_review: document.getElementById("section-needs-review"),
  };
  const sectionCards = document.querySelectorAll(".history-section-card[data-history-section]");
  let activeSection = null;
  let cachedSections = null;
  let cachedRecentOneMonth = [];

  const SECTION_BADGES = {
    deleted_records: { label: "Deleted Records", cls: "text-bg-danger" },
    edited_records: { label: "Edited Records", cls: "text-bg-primary" },
    duplicates: { label: "Merge Option", cls: "text-bg-dark" },
    merge_option: { label: "Merge Option", cls: "text-bg-dark" },
    needs_review: { label: "Needs Review", cls: "text-bg-warning" },
  };

  function sectionBadgeHtml(sectionKey) {
    const info = SECTION_BADGES[sectionKey] || {
      label: String(sectionKey || "Other").replaceAll("_", " "),
      cls: "text-bg-secondary",
    };
    return `<span class="badge ${info.cls}">${escapeHtml(info.label)}</span>`;
  }

  function renderRecentOneMonth(items) {
    if (!items.length) {
      recentMonthTableBody.innerHTML =
        '<tr><td colspan="9" class="text-center py-4 text-muted">No changes recorded in the last 1 month for this selection.</td></tr>';
      return;
    }
    recentMonthTableBody.innerHTML = items
      .map(
        (entry) => `
      <tr>
        <td class="text-nowrap">${formatTimestamp(entry.created_at)}</td>
        <td>${sectionBadgeHtml(entry.section)}</td>
        <td>${escapeHtml(entry.academic_year || "—")}</td>
        <td class="fw-semibold">${escapeHtml(entry.record_label)}</td>
        <td>${actionBadgeHtml(entry.action)}</td>
        <td>${escapeHtml(entry.field_or_target)}</td>
        <td class="text-muted">${escapeHtml(entry.previous_value ?? "—")}</td>
        <td>${escapeHtml(entry.new_value ?? "—")}</td>
        <td>${adminBadgeHtml(entry.performed_by)}</td>
      </tr>
    `
      )
      .join("");
  }

  function renderActiveSection() {
    if (!activeSection) {
      renderRecentOneMonth(cachedRecentOneMonth || []);
      return;
    }
    if (!cachedSections) return;
    if (activeSection === "deleted_records") {
      renderDeletedRecords(cachedSections.deleted_records || []);
      renderDeletedActivity(cachedSections.deleted_activity || []);
    } else if (activeSection === "edited_records") {
      renderStandardHistoryTable(
        editedTableBody,
        cachedSections.edited_records || [],
        "No edited record changes recorded for this selection."
      );
    } else if (activeSection === "duplicates") {
      renderStandardHistoryTable(
        duplicatesTableBody,
        cachedSections.duplicates || [],
        "No merge history recorded for this selection.",
        true
      );
    } else if (activeSection === "needs_review") {
      renderStandardHistoryTable(
        needsReviewTableBody,
        cachedSections.needs_review || [],
        "No needs review changes recorded for this selection."
      );
    }
  }

  function setActiveSection(sectionKey) {
    activeSection = activeSection === sectionKey ? null : sectionKey;
    sectionCards.forEach((card) => {
      const isSelected = card.dataset.historySection === activeSection;
      card.classList.toggle("is-active", isSelected);
      card.setAttribute("aria-expanded", String(isSelected));
    });
    if (recentMonthSection) {
      recentMonthSection.classList.toggle("d-none", Boolean(activeSection));
    }
    Object.entries(sectionElements).forEach(([key, element]) => {
      if (element) {
        element.classList.toggle("d-none", key !== activeSection);
      }
    });
    renderActiveSection();
  }

  const ACTION_BADGES = {
    deleted: { label: "Deleted", cls: "text-bg-danger" },
    restored: { label: "Restored", cls: "text-bg-success" },
    edited: { label: "Edited", cls: "text-bg-primary" },
    status_updated: { label: "Status Updated", cls: "text-bg-info" },
    approve: { label: "Approved", cls: "text-bg-success" },
    reject: { label: "Rejected", cls: "text-bg-danger" },
    request_correction: { label: "Correction Requested", cls: "text-bg-warning" },
    document_uploaded: { label: "Document Uploaded", cls: "text-bg-primary" },
    document_deleted: { label: "Document Removed", cls: "text-bg-secondary" },
    merged_duplicates: { label: "Merged Duplicates", cls: "text-bg-primary" },
    corrected: { label: "Corrected", cls: "text-bg-info" },
    reviewed: { label: "Reviewed", cls: "text-bg-secondary" },
    revalidated: { label: "Revalidated", cls: "text-bg-success" },
  };

  function formatTimestamp(isoString) {
    if (!isoString) return "—";
    const parsed = new Date(isoString);
    return Number.isNaN(parsed.getTime()) ? escapeHtml(isoString) : escapeHtml(parsed.toLocaleString());
  }

  function actionBadgeHtml(action) {
    const info = ACTION_BADGES[action] || {
      label: String(action || "Updated").replaceAll("_", " "),
      cls: "text-bg-secondary",
    };
    return `<span class="badge ${info.cls}">${escapeHtml(info.label)}</span>`;
  }

  function adminBadgeHtml(username) {
    return `<span class="badge bg-light text-dark border"><i class="bi bi-person-badge me-1 text-primary"></i>${escapeHtml(username || "—")}</span>`;
  }

  function renderDeletedRecords(applications) {
    if (!applications.length) {
      deletedTableBody.innerHTML =
        '<tr><td colspan="9" class="text-center py-4 text-muted">No deleted records for this selection.</td></tr>';
      return;
    }

    deletedTableBody.innerHTML = applications
      .map(
        (application) => `
      <tr>
        <td class="fw-semibold">APP-${String(application.application_id).padStart(4, "0")}</td>
        <td>${escapeHtml(application.academic_year || "—")}</td>
        <td>${escapeHtml(application.student_name)}</td>
        <td>${escapeHtml(application.college_name || "—")}</td>
        <td>${escapeHtml(application.scholarship_name || "—")}</td>
        <td class="text-center">${statusBadgeHtml(application.application_status)}</td>
        <td>${adminBadgeHtml(application.deleted_by)}</td>
        <td>${formatTimestamp(application.deleted_at)}</td>
        <td class="text-center">
          <button type="button" class="btn btn-outline-success btn-sm btn-restore-application"
                  data-id="${application.deleted_record_id}">
            <i class="bi bi-arrow-counterclockwise me-1"></i>Restore
          </button>
        </td>
      </tr>
    `
      )
      .join("");
  }

  function renderStandardHistoryTable(tbody, items, emptyMessage, includeDetailsColumn = false) {
    const colspan = includeDetailsColumn ? 9 : 8;
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="${colspan}" class="text-center py-4 text-muted">${escapeHtml(emptyMessage)}</td></tr>`;
      return;
    }

    tbody.innerHTML = items
      .map(
        (entry) => `
      <tr>
        <td class="text-nowrap">${formatTimestamp(entry.created_at)}</td>
        <td>${escapeHtml(entry.academic_year || "—")}</td>
        <td class="fw-semibold">${escapeHtml(entry.record_label)}</td>
        <td>${actionBadgeHtml(entry.action)}</td>
        <td>${escapeHtml(entry.field_or_target)}</td>
        <td class="text-muted">${escapeHtml(entry.previous_value ?? "—")}</td>
        <td>${escapeHtml(entry.new_value ?? "—")}</td>
        ${includeDetailsColumn ? `<td class="small text-muted">${escapeHtml(entry.details || "—")}</td>` : ""}
        <td>${adminBadgeHtml(entry.performed_by)}</td>
      </tr>
    `
      )
      .join("");
  }

  function renderDeletedActivity(items) {
    if (!items.length) {
      deletedActivityTableBody.innerHTML =
        '<tr><td colspan="8" class="text-center py-3 text-muted">No deletion or restore activity recorded yet.</td></tr>';
      return;
    }
    deletedActivityTableBody.innerHTML = items
      .map(
        (entry) => `
      <tr>
        <td class="text-nowrap">${formatTimestamp(entry.created_at)}</td>
        <td>${escapeHtml(entry.academic_year || "—")}</td>
        <td class="fw-semibold">${escapeHtml(entry.record_label)}</td>
        <td>${actionBadgeHtml(entry.action)}</td>
        <td class="text-muted">${escapeHtml(entry.previous_value ?? "—")}</td>
        <td>${escapeHtml(entry.new_value ?? "—")}</td>
        <td class="small text-muted">${escapeHtml(entry.details || "—")}</td>
        <td>${adminBadgeHtml(entry.performed_by)}</td>
      </tr>
    `
      )
      .join("");
  }

  function syncAdminOptions(administrators) {
    const currentSelection = adminSelect.value;
    const options = ['<option value="">All Administrators</option>'].concat(
      (administrators || []).map(
        (name) =>
          `<option value="${escapeHtml(name)}" ${name === currentSelection ? "selected" : ""}>${escapeHtml(name)}</option>`
      )
    );
    adminSelect.innerHTML = options.join("");
  }

  function updateSectionCounts(counts) {
    const deletedArchived = counts.deleted_records || 0;
    const deletedEvents = counts.deleted_activity || 0;
    const editedCount = counts.edited_records || 0;
    const duplicatesCount = counts.duplicates || 0;
    const needsReviewCount = counts.needs_review || 0;
    const recentMonthCount = counts.recent_one_month || 0;

    document.getElementById("countDeletedRecords").textContent = deletedArchived;
    document.getElementById("countEditedRecords").textContent = editedCount;
    document.getElementById("countDuplicates").textContent = duplicatesCount;
    document.getElementById("countNeedsReview").textContent = needsReviewCount;

    document.getElementById("badgeRecentMonthSection").textContent =
      `${recentMonthCount} change${recentMonthCount === 1 ? "" : "s"} in last 1 month`;
    document.getElementById("badgeDeletedSection").textContent =
      `${deletedArchived} archived`;
    document.getElementById("badgeDeletedActivity").textContent =
      `${deletedEvents} event${deletedEvents === 1 ? "" : "s"}`;
    document.getElementById("badgeEditedSection").textContent =
      `${editedCount} change${editedCount === 1 ? "" : "s"}`;
    document.getElementById("badgeDuplicatesSection").textContent =
      `${duplicatesCount} merge${duplicatesCount === 1 ? "" : "s"}`;
    document.getElementById("badgeNeedsReviewSection").textContent =
      `${needsReviewCount} change${needsReviewCount === 1 ? "" : "s"}`;
  }

  async function loadHistory() {
    const params = new URLSearchParams();
    if (yearSelect.value) params.set("academic_year", yearSelect.value);
    if (adminSelect.value) params.set("admin", adminSelect.value);

    try {
      const data = await apiFetch(`/api/history?${params}`);
      cachedSections = data.sections || {};
      cachedRecentOneMonth = data.recent_one_month || [];
      syncAdminOptions(data.administrators || []);
      updateSectionCounts(data.counts || {});
      renderActiveSection();
    } catch (error) {
      const msg = escapeHtml(error.message);
      recentMonthTableBody.innerHTML = `<tr><td colspan="9" class="text-center py-4 text-danger">${msg}</td></tr>`;
      deletedTableBody.innerHTML = `<tr><td colspan="9" class="text-center py-4 text-danger">${msg}</td></tr>`;
      deletedActivityTableBody.innerHTML = `<tr><td colspan="8" class="text-center py-3 text-danger">${msg}</td></tr>`;
      editedTableBody.innerHTML = `<tr><td colspan="8" class="text-center py-4 text-danger">${msg}</td></tr>`;
      duplicatesTableBody.innerHTML = `<tr><td colspan="9" class="text-center py-4 text-danger">${msg}</td></tr>`;
      needsReviewTableBody.innerHTML = `<tr><td colspan="8" class="text-center py-4 text-danger">${msg}</td></tr>`;
      showToast(error.message, "danger");
    }
  }

  yearSelect.addEventListener("change", () => {
    const url = new URL(window.location.href);
    url.searchParams.set("academic_year", yearSelect.value);
    window.history.replaceState({}, "", url);
    loadHistory();
  });

  adminSelect.addEventListener("change", () => {
    loadHistory();
  });

  deletedTableBody.addEventListener("click", async (event) => {
    const button = event.target.closest(".btn-restore-application");
    if (!button) return;
    button.disabled = true;
    try {
      const data = await apiFetch(`/api/deleted-applications/${button.dataset.id}/restore`, {
        method: "POST",
      });
      showToast(data.message, "success");
      await loadHistory();
    } catch (error) {
      button.disabled = false;
      showToast(error.message, "danger");
    }
  });

  sectionCards.forEach((card) => {
    card.addEventListener("click", () => {
      setActiveSection(card.dataset.historySection);
    });
  });

  loadHistory();
})();
