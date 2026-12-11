/**
 * Students Directory & Scholarship Schemes controller.
 */
(function () {
  const { escapeHtml, showToast, apiFetch } = window.SSMS;

  const studentModal = new bootstrap.Modal(document.getElementById("studentModal"));
  const scholarshipModal = new bootstrap.Modal(document.getElementById("scholarshipModal"));
  const tableBody = document.getElementById("studentsTableBody");
  let studentsCache = [];

  async function loadStudents() {
    const search = document.getElementById("studentSearchQuery").value.trim();
    const accountNo = document.getElementById("studentSearchAccountNo").value.trim();
    const mobileNumber = document.getElementById("studentSearchMobile").value.trim();
    const dept = document.getElementById("studentFilterDept").value;
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (accountNo) params.set("account_no", accountNo);
    if (mobileNumber) params.set("mobile_number", mobileNumber);
    if (dept) params.set("department", dept);

    try {
      const data = await apiFetch(`/api/students?${params.toString()}`);
      studentsCache = data.students || [];
      renderStudents(studentsCache);
    } catch (err) {
      showToast(err.message, "danger");
    }
  }

  function renderStudents(list) {
    document.getElementById("studentsCountBadge").textContent = `${list.length} Student${list.length === 1 ? "" : "s"}`;
    if (list.length === 0) {
      tableBody.innerHTML = '<tr><td colspan="11" class="text-center py-4 text-muted">No students found.</td></tr>';
      return;
    }

    tableBody.innerHTML = list
      .map(
        (st) => `
      <tr>
        <td class="fw-semibold">${escapeHtml(st.student_name)}</td>
        <td>${escapeHtml(st.location || "-")}</td>
        <td>${escapeHtml(st.college_name)}</td>
        <td>${escapeHtml(st.course || st.degree || "-")}</td>
        <td>${escapeHtml(st.current_year)}</td>
        <td>${escapeHtml(st.bank_name || "-")}</td>
        <td>${escapeHtml(st.account_no || "-")}</td>
        <td>${escapeHtml(st.ifsc_code || "-")}</td>
        <td>${escapeHtml(st.mobile_number)}</td>
        <td class="text-center">
          <span class="badge bg-primary rounded-pill">${st.application_count ?? 0}</span>
        </td>
        <td class="text-center">
          <div class="btn-group btn-group-sm">
            <a href="/students/${st.student_id}" class="btn btn-outline-primary"><i class="bi bi-eye"></i> View</a>
            <button type="button" class="btn btn-outline-secondary btn-edit-student" data-id="${st.student_id}"><i class="bi bi-pencil"></i> Edit</button>
            <button type="button" class="btn btn-outline-danger btn-delete-student" data-id="${st.student_id}" data-name="${escapeHtml(st.student_name)}"><i class="bi bi-trash"></i></button>
          </div>
        </td>
      </tr>
    `
      )
      .join("");
  }

  document.getElementById("studentSearchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    loadStudents();
  });

  document.getElementById("btnResetStudentSearch").addEventListener("click", () => {
    document.getElementById("studentSearchForm").reset();
    loadStudents();
  });

  document.getElementById("btnAddScholarship").addEventListener("click", () => {
    document.getElementById("scholarshipForm").reset();
    scholarshipModal.show();
  });

  tableBody.addEventListener("click", async (e) => {
    const editBtn = e.target.closest(".btn-edit-student");
    if (editBtn) {
      const id = Number(editBtn.getAttribute("data-id"));
      const st = studentsCache.find((s) => s.student_id === id);
      if (!st) return;

      document.getElementById("studentForm").reset();
      document.getElementById("studentFormError").classList.add("d-none");
      document.getElementById("editStudentId").value = st.student_id;
      document.getElementById("studentModalTitle").textContent = `Edit Student: ${st.student_name}`;

      document.getElementById("stName").value = st.student_name || "";
      document.getElementById("stLocation").value = st.location || "";
      document.getElementById("stDob").value = st.date_of_birth || "";
      document.getElementById("stGender").value = st.gender || "";
      document.getElementById("stMobile").value = st.mobile_number || "";
      document.getElementById("stBankName").value = st.bank_name || "";
      document.getElementById("stBankBranch").value = st.bank_branch || "";
      document.getElementById("stAccountNo").value = st.account_no || "";
      document.getElementById("stIfscCode").value = st.ifsc_code || "";
      document.getElementById("stEmail").value = st.email || "";
      document.getElementById("stCommunity").value = st.community || "";
      document.getElementById("stCommunityCert").value = st.community_certificate_attached || "";
      document.getElementById("stIncome").value = st.income || "";
      document.getElementById("stIncomeCert").value = st.income_certificate_attached || "";
      document.getElementById("stAddress").value = st.address || "";
      document.getElementById("stCollege").value = st.college_name || "";
      document.getElementById("stCourse").value = st.course || st.degree || "";
      document.getElementById("stYear").value = st.current_year || "";
      studentModal.show();
      return;
    }

    const delBtn = e.target.closest(".btn-delete-student");
    if (delBtn) {
      const id = delBtn.getAttribute("data-id");
      const name = delBtn.getAttribute("data-name");
      if (!confirm(`Delete student "${name}" and all associated scholarship applications?`)) return;
      try {
        const data = await apiFetch(`/api/students/${id}`, { method: "DELETE" });
        showToast(data.message, "success");
        loadStudents();
      } catch (err) {
        showToast(err.message, "danger");
      }
    }
  });

  document.getElementById("studentForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errBox = document.getElementById("studentFormError");
    errBox.classList.add("d-none");
    const editId = document.getElementById("editStudentId").value;
    const formData = new FormData(e.target);

    try {
      const url = editId ? `/api/students/${editId}` : "/api/students";
      const method = editId ? "PUT" : "POST";
      const data = await apiFetch(url, { method, body: formData });
      studentModal.hide();
      showToast(data.message, "success");
      loadStudents();
    } catch (err) {
      errBox.textContent = err.message;
      errBox.classList.remove("d-none");
    }
  });

  document.getElementById("scholarshipForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const data = await apiFetch("/api/scholarships", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          scholarship_name: document.getElementById("schName").value.trim(),
          scholarship_category: document.getElementById("schCategory").value.trim(),
          scholarship_description: document.getElementById("schDesc").value.trim(),
        }),
      });
      scholarshipModal.hide();
      showToast(data.message, "success");
      const sch = data.scholarship;
      const tbody = document.getElementById("scholarshipsTableBody");
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="fw-bold text-primary">SCH-${String(sch.scholarship_id).padStart(3, "0")}</td>
        <td class="fw-semibold">${escapeHtml(sch.scholarship_name)}</td>
        <td><span class="badge bg-primary bg-opacity-10 text-primary border border-primary-subtle">${escapeHtml(sch.scholarship_category)}</span></td>
        <td class="text-muted small">${escapeHtml(sch.scholarship_description || "-")}</td>
      `;
      tbody.appendChild(tr);
      document.getElementById("schemesCountBadge").textContent = `${tbody.querySelectorAll("tr").length} Schemes`;
    } catch (err) {
      showToast(err.message, "danger");
    }
  });

  loadStudents();
})();
