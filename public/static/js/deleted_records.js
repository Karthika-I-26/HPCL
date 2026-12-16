(function () {
  const { escapeHtml, showToast, apiFetch, statusBadgeHtml } = window.SSMS;
  const yearSelect = document.getElementById("deletedAcademicYear");
  const tableBody = document.getElementById("deletedApplicationsTableBody");

  async function loadDeletedApplications() {
    tableBody.innerHTML =
      '<tr><td colspan="8" class="text-center py-4 text-muted">Loading deleted records...</td></tr>';
    const params = new URLSearchParams();
    if (yearSelect.value) params.set("academic_year", yearSelect.value);
    try {
      const data = await apiFetch(`/api/deleted-applications?${params}`);
      if (!data.applications.length) {
        tableBody.innerHTML =
          '<tr><td colspan="8" class="text-center py-4 text-muted">No deleted records for this academic year.</td></tr>';
        return;
      }

      tableBody.innerHTML = data.applications.map((application) => `
        <tr>
          <td>APP-${String(application.application_id).padStart(4, "0")}</td>
          <td>${escapeHtml(application.academic_year)}</td>
          <td>${escapeHtml(application.student_name)}</td>
          <td>${escapeHtml(application.college_name || "-")}</td>
          <td>${escapeHtml(application.scholarship_name || "-")}</td>
          <td class="text-center">${statusBadgeHtml(application.application_status)}</td>
          <td>${escapeHtml(application.deleted_at ? new Date(application.deleted_at).toLocaleString() : "")}</td>
          <td class="text-center">
            <button type="button" class="btn btn-outline-success btn-sm btn-restore-application"
                    data-id="${application.deleted_record_id}">
              <i class="bi bi-arrow-counterclockwise me-1"></i>Restore
            </button>
          </td>
        </tr>
      `).join("");
    } catch (error) {
      tableBody.innerHTML = `<tr><td colspan="8" class="text-center py-4 text-danger">${escapeHtml(error.message)}</td></tr>`;
      showToast(error.message, "danger");
    }
  }

  yearSelect.addEventListener("change", () => {
    const url = new URL(window.location.href);
    url.searchParams.set("academic_year", yearSelect.value);
    window.history.replaceState({}, "", url);
    loadDeletedApplications();
  });

  tableBody.addEventListener("click", async (event) => {
    const button = event.target.closest(".btn-restore-application");
    if (!button) return;
    button.disabled = true;
    try {
      const data = await apiFetch(`/api/deleted-applications/${button.dataset.id}/restore`, {
        method: "POST",
      });
      showToast(data.message, "success");
      await loadDeletedApplications();
    } catch (error) {
      button.disabled = false;
      showToast(error.message, "danger");
    }
  });

  loadDeletedApplications();
})();
