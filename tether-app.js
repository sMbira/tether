/**
 * Shared client utilities for the Tether interactive frontend pages.
 */
(function (global) {
    const TOKEN_KEY = "tether_auth_token";
    const USER_KEY = "tether_auth_user";

    function escapeHtml(value) {
        if (value === null || value === undefined) return "";
        return String(value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function getToken() {
        try {
            return localStorage.getItem(TOKEN_KEY) || "";
        } catch (_err) {
            return "";
        }
    }

    function getStoredUser() {
        try {
            const raw = localStorage.getItem(USER_KEY);
            return raw ? JSON.parse(raw) : null;
        } catch (_err) {
            return null;
        }
    }

    function setAuth(token, user) {
        try {
            localStorage.setItem(TOKEN_KEY, token);
            localStorage.setItem(USER_KEY, JSON.stringify(user));
        } catch (_err) {
            // ignore storage errors
        }
        syncNavAccountLink();
    }

    function clearAuth() {
        try {
            localStorage.removeItem(TOKEN_KEY);
            localStorage.removeItem(USER_KEY);
        } catch (_err) {
            // ignore
        }
        syncNavAccountLink();
    }

    async function apiFetch(path, options = {}) {
        const headers = Object.assign(
            { Accept: "application/json" },
            options.headers || {}
        );
        if (options.body && typeof options.body === "object" && !(options.body instanceof FormData)) {
            headers["Content-Type"] = "application/json";
            options = Object.assign({}, options, { body: JSON.stringify(options.body) });
        }
        const token = getToken();
        if (token && !headers.Authorization) {
            headers.Authorization = `Bearer ${token}`;
        }

        const res = await fetch(path, Object.assign({}, options, { headers }));
        let data = {};
        try {
            data = await res.json();
        } catch (_err) {
            data = {};
        }

        if (!res.ok) {
            const details = Array.isArray(data.details) ? ` ${data.details.join(" ")}` : "";
            const err = new Error((data.error || `Request failed (${res.status})`) + details);
            err.status = res.status;
            err.data = data;
            throw err;
        }
        return data;
    }

    async function downloadReceipt(appointmentId, receiptType, format = "html") {
        const token = getToken();
        if (!token) {
            throw new Error("Please sign in to download receipts.");
        }
        const url = `/api/appointments/${appointmentId}/receipt/${receiptType}?format=${encodeURIComponent(format)}`;
        const res = await fetch(url, {
            headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) {
            let msg = `Could not download receipt (${res.status})`;
            try {
                const errData = await res.json();
                if (errData.error) msg = errData.error;
            } catch (_err) {
                // ignore
            }
            throw new Error(msg);
        }

        const blob = await res.blob();
        const disposition = res.headers.get("Content-Disposition") || "";
        const match = disposition.match(/filename="([^"]+)"/);
        const filename = match
            ? match[1]
            : `Tether-${receiptType}-Receipt-${appointmentId}.${format}`;

        const blobUrl = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = blobUrl;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
    }

    async function downloadRecordsBook(petName = "", ownerId = "") {
        const token = getToken();
        if (!token) {
            throw new Error("Please sign in to download your medical records book.");
        }
        const params = new URLSearchParams();
        if (petName) params.set("pet_name", petName);
        if (ownerId) params.set("owner_id", String(ownerId));
        const qs = params.toString();
        const url = `/api/records/book/download${qs ? "?" + qs : ""}`;
        const res = await fetch(url, {
            headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) {
            let msg = `Could not download records book (${res.status})`;
            try {
                const errData = await res.json();
                if (errData.error) msg = errData.error;
            } catch (_err) {
                // ignore
            }
            throw new Error(msg);
        }
        const blob = await res.blob();
        const disposition = res.headers.get("Content-Disposition") || "";
        const match = disposition.match(/filename="([^"]+)"/);
        const filename = match ? match[1] : "Tether-Medical-Records-Book.html";
        const blobUrl = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = blobUrl;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(blobUrl), 2000);
    }

    async function refreshSessionUser() {
        if (!getToken()) {
            syncNavAccountLink();
            return null;
        }
        try {
            const res = await apiFetch("/api/auth/me");
            if (res.user) {
                localStorage.setItem(USER_KEY, JSON.stringify(res.user));
                syncNavAccountLink();
                return res.user;
            }
        } catch (err) {
            if (err.status === 401) {
                clearAuth();
            }
        }
        return null;
    }

    function roleDisplayName(role) {
        const map = {
            admin: "Admin",
            clinic_manager: "Clinic Mgr",
            finance_manager: "Finance",
            staff: "Staff",
            medical_supplier: "Supplier",
            vet: "Vet",
            pet_owner: "Owner",
        };
        return map[role] || "Account";
    }

    function renderProgressStepper(progress) {
        if (!progress) return "";
        if (progress.stage === "cancelled") {
            return `<div class="progress-box" style="background:#fef2f2; border-color:#f5b5b5;">
                <strong style="color:#9b1c1c;">Status: Cancelled</strong>
                <p class="progress-hint">${escapeHtml(progress.next_action_hint || "")}</p>
            </div>`;
        }
        const pills = (progress.steps || []).map((s, idx) => {
            const cls = s.active ? "active" : s.done ? "done" : "";
            const prefix = s.done && !s.active ? "✓ " : `${idx + 1}. `;
            return `<span class="progress-step-pill ${cls}">${prefix}${escapeHtml(s.label)}</span>`;
        }).join("");

        return `
            <div class="progress-box">
                <div class="progress-head">
                    <strong style="color:#0f5c52;">Progress: Step ${progress.current_step} of ${progress.total_steps} &mdash; ${escapeHtml(progress.stage_label)}</strong>
                    <span class="badge">${progress.percent}%</span>
                </div>
                <div class="progress-bar-track">
                    <div class="progress-bar-fill" style="width:${progress.percent}%;"></div>
                </div>
                <div class="progress-steps-row">${pills}</div>
                <p class="progress-hint">${escapeHtml(progress.next_action_hint || "")}</p>
            </div>
        `;
    }

    function syncNavAccountLink() {
        const link = document.querySelector('nav a[href="account.html"]');
        if (!link) return;
        const user = getStoredUser();
        if (user && user.name) {
            const firstName = user.name.split(/\s+/)[0];
            link.textContent = `${firstName} (${roleDisplayName(user.role)})`;
        } else {
            link.textContent = "Account";
        }
    }

    function showBanner(el, type, htmlMessage) {
        if (!el) return;
        el.className = `status-banner visible ${type}`;
        el.innerHTML = htmlMessage;
    }

    function hideBanner(el) {
        if (!el) return;
        el.className = "status-banner";
        el.innerHTML = "";
    }

    function renderStars(rating) {
        const rounded = Math.round(Number(rating) || 0);
        const full = "★".repeat(Math.max(0, Math.min(5, rounded)));
        const empty = "☆".repeat(Math.max(0, 5 - rounded));
        return `${full}${empty}`;
    }

    function formatCurrency(amount) {
        return `$${Number(amount || 0).toFixed(2)}`;
    }

    function formatDateTime(isoStr) {
        if (!isoStr) return "";
        const dt = new Date(isoStr);
        if (Number.isNaN(dt.getTime())) return isoStr;
        return dt.toLocaleString(undefined, {
            year: "numeric",
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
        });
    }

    function formatServiceType(type) {
        if (type === "telemedicine") return "Telemedicine Video";
        if (type === "home_visit") return "Home Visit";
        return "In-Clinic Visit";
    }

    /* ===== Unified Site-Wide Email, Phone & Password Validation ===== */
    const EMAIL_RE = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,24}$/;
    const PHONE_ALLOWED_RE = /^\+?[0-9\s().-]+$/;

    function validateEmail(raw, required = true) {
        const value = String(raw || "").trim();
        if (!value) {
            return required
                ? { valid: false, message: "Email address is required." }
                : { valid: true, message: "" };
        }
        if (value.length > 254 || value.includes("..")) {
            return { valid: false, message: "Please enter a valid email address (e.g. name@example.com)." };
        }
        const local = value.split("@")[0];
        if (local.startsWith(".") || local.endsWith(".") || !EMAIL_RE.test(value)) {
            return { valid: false, message: "Please enter a valid email address (e.g. name@example.com)." };
        }
        return { valid: true, message: "" };
    }

    function validatePhone(raw, required = false) {
        const value = String(raw || "").trim();
        if (!value) {
            return required
                ? { valid: false, message: "Phone number is required (7 to 15 digits)." }
                : { valid: true, message: "" };
        }
        if (!PHONE_ALLOWED_RE.test(value)) {
            return {
                valid: false,
                message: "Phone number may only contain digits, +, spaces, hyphens, dots, or parentheses.",
            };
        }
        const openParens = (value.match(/\(/g) || []).length;
        const closeParens = (value.match(/\)/g) || []).length;
        if (openParens !== closeParens) {
            return { valid: false, message: "Phone number has unmatched parentheses." };
        }
        const digitCount = (value.match(/\d/g) || []).length;
        if (digitCount < 7 || digitCount > 15) {
            return { valid: false, message: "Phone number must contain between 7 and 15 digits." };
        }
        return { valid: true, message: "" };
    }

    function validatePasswordStrength(raw) {
        const value = String(raw || "");
        const checks = {
            length: value.length >= 8 && value.length <= 128,
            noSpaces: value.length > 0 && !/\s/.test(value),
            upper: /[A-Z]/.test(value),
            lower: /[a-z]/.test(value),
            digit: /\d/.test(value),
            special: /[^A-Za-z0-9\s]/.test(value),
        };
        const missing = [];
        if (!checks.length) missing.push("8+ characters");
        if (!checks.upper) missing.push("1 uppercase letter");
        if (!checks.lower) missing.push("1 lowercase letter");
        if (!checks.digit) missing.push("1 number");
        if (!checks.special) missing.push("1 special character");
        if (/\s/.test(value)) missing.push("no spaces");

        const valid = Object.values(checks).every(Boolean);
        return {
            valid,
            checks,
            message: valid ? "" : `Password needs: ${missing.join(", ")}.`,
        };
    }

    function ensureErrorEl(input) {
        let next = input.nextElementSibling;
        if (next && next.classList.contains("field-error")) return next;
        const el = document.createElement("small");
        el.className = "field-error";
        el.setAttribute("aria-live", "polite");
        input.insertAdjacentElement("afterend", el);
        return el;
    }

    function ensurePasswordChecklist(input) {
        const errEl = ensureErrorEl(input);
        let box = errEl.nextElementSibling;
        if (box && box.classList.contains("password-checklist")) return box;
        box = document.createElement("div");
        box.className = "password-checklist";
        box.innerHTML = [
            ["length", "8+ chars"],
            ["upper", "Uppercase (A-Z)"],
            ["lower", "Lowercase (a-z)"],
            ["digit", "Number (0-9)"],
            ["special", "Special (!@#$)"],
            ["noSpaces", "No spaces"],
        ]
            .map(([k, label]) => `<span class="pw-rule" data-rule="${k}">${label}</span>`)
            .join("");
        errEl.insertAdjacentElement("afterend", box);
        return box;
    }

    function validateField(input, showValidState = true) {
        const type = (input.getAttribute("type") || "").toLowerCase();
        const isRequired = input.hasAttribute("required");
        const errEl = ensureErrorEl(input);

        let result = { valid: true, message: "" };
        if (type === "email") {
            result = validateEmail(input.value, isRequired);
        } else if (type === "tel") {
            result = validatePhone(input.value, isRequired);
        } else if (type === "password") {
            if (input.dataset.validateStrength === "true") {
                result = validatePasswordStrength(input.value);
                const checklist = ensurePasswordChecklist(input);
                const hasTyped = input.value.length > 0;
                checklist.querySelectorAll(".pw-rule").forEach((pill) => {
                    const ok = Boolean(result.checks[pill.dataset.rule]);
                    pill.classList.toggle("met", ok);
                    pill.classList.toggle("unmet", !ok && (hasTyped || input.dataset.touched === "true"));
                    const baseText = pill.textContent.replace(/^[✓✗]\s*/, "");
                    pill.textContent = ok ? `✓ ${baseText}` : baseText;
                });
            } else {
                const ok = !isRequired || input.value.length > 0;
                result = { valid: ok, message: ok ? "" : "Password is required." };
            }
        } else {
            return true;
        }

        const isEmptyOptional = !isRequired && !String(input.value || "").trim();
        input.classList.toggle("input-invalid", !result.valid);
        input.classList.toggle("input-valid", result.valid && showValidState && !isEmptyOptional);
        errEl.textContent = result.message;
        errEl.classList.toggle("visible", !result.valid && Boolean(result.message));
        return result.valid;
    }

    function attachFormValidation(form) {
        if (!form || form.dataset.validationAttached === "true") return;
        const inputs = Array.from(
            form.querySelectorAll('input[type="email"], input[type="tel"], input[type="password"]')
        );
        if (!inputs.length) return;

        form.dataset.validationAttached = "true";
        inputs.forEach((input) => {
            ensureErrorEl(input);
            if (input.type === "password" && input.dataset.validateStrength === "true") {
                ensurePasswordChecklist(input);
            }
            input.addEventListener("blur", () => {
                input.dataset.touched = "true";
                validateField(input, true);
            });
            input.addEventListener("input", () => {
                if (input.dataset.touched === "true" || input.dataset.validateStrength === "true") {
                    validateField(input, true);
                }
            });
        });

        // Capture phase ensures invalid submissions stop before page-specific fetch handlers run
        form.addEventListener(
            "submit",
            (event) => {
                let firstInvalid = null;
                inputs.forEach((input) => {
                    if (input.disabled || input.offsetParent === null) return;
                    input.dataset.touched = "true";
                    const ok = validateField(input, true);
                    if (!ok && !firstInvalid) firstInvalid = input;
                });
                if (firstInvalid) {
                    event.preventDefault();
                    event.stopImmediatePropagation();
                    firstInvalid.focus();
                }
            },
            true
        );

        form.addEventListener("reset", () => {
            setTimeout(() => {
                inputs.forEach((input) => {
                    delete input.dataset.touched;
                    input.classList.remove("input-invalid", "input-valid");
                    const errEl = ensureErrorEl(input);
                    errEl.textContent = "";
                    errEl.classList.remove("visible");
                    if (input.dataset.validateStrength === "true") {
                        const checklist = ensurePasswordChecklist(input);
                        checklist.querySelectorAll(".pw-rule").forEach((pill) => {
                            pill.classList.remove("met", "unmet");
                            pill.textContent = pill.textContent.replace(/^[✓✗]\s*/, "");
                        });
                    }
                });
            }, 0);
        });
    }

    function initSiteWideValidation() {
        document.querySelectorAll("form").forEach(attachFormValidation);
    }

    /* ===== Dynamic Dependent Pet Species -> Breed Dropdowns ===== */
    let breedsCatalogCache = null;
    let breedsCatalogPromise = null;

    async function loadBreedsCatalog() {
        if (breedsCatalogCache) return breedsCatalogCache;
        if (!breedsCatalogPromise) {
            breedsCatalogPromise = apiFetch("/api/breeds")
                .then((data) => {
                    breedsCatalogCache = data.breeds || {};
                    return breedsCatalogCache;
                })
                .catch(() => ({}));
        }
        return breedsCatalogPromise;
    }

    function ensureCustomBreedInput(breedSelect) {
        let next = breedSelect.nextElementSibling;
        if (next && next.classList.contains("custom-breed-input")) return next;
        const input = document.createElement("input");
        input.type = "text";
        input.className = "custom-breed-input hidden";
        input.placeholder = "Type your pet's breed or species...";
        input.style.marginTop = "8px";
        breedSelect.insertAdjacentElement("afterend", input);
        return input;
    }

    function toggleCustomBreedInput(breedSelect) {
        const customInput = ensureCustomBreedInput(breedSelect);
        const isOther = breedSelect.value === "Other (Specify)";
        customInput.classList.toggle("hidden", !isOther);
        if (!isOther) customInput.value = "";
    }

    function populateBreedSelect(breedSelect, species, catalog, preferredBreed = "") {
        const list = catalog[species] || catalog.Other || ["Other (Specify)"];
        const optionsHtml =
            `<option value="">-- Select ${escapeHtml(species)} breed --</option>` +
            list.map((b) => `<option value="${escapeHtml(b)}">${escapeHtml(b)}</option>`).join("");
        breedSelect.innerHTML = optionsHtml;

        const customInput = ensureCustomBreedInput(breedSelect);
        if (preferredBreed) {
            const exact = list.find((b) => b.toLowerCase() === preferredBreed.toLowerCase());
            if (exact) {
                breedSelect.value = exact;
                toggleCustomBreedInput(breedSelect);
            } else {
                breedSelect.value = "Other (Specify)";
                toggleCustomBreedInput(breedSelect);
                customInput.value = preferredBreed;
            }
        } else {
            breedSelect.value = "";
            toggleCustomBreedInput(breedSelect);
        }
    }

    async function bindSpeciesBreedDropdown(speciesSelect, breedSelect, initialBreed = "") {
        if (!speciesSelect || !breedSelect) return;
        const catalog = await loadBreedsCatalog();
        populateBreedSelect(breedSelect, speciesSelect.value || "Dog", catalog, initialBreed);

        if (breedSelect.dataset.breedBound === "true") return;
        breedSelect.dataset.breedBound = "true";

        speciesSelect.addEventListener("change", () => {
            populateBreedSelect(breedSelect, speciesSelect.value || "Dog", catalog, "");
        });

        breedSelect.addEventListener("change", () => {
            toggleCustomBreedInput(breedSelect);
        });

        const form = breedSelect.closest("form");
        if (form) {
            form.addEventListener("reset", () => {
                setTimeout(() => {
                    populateBreedSelect(breedSelect, speciesSelect.value || "Dog", catalog, "");
                }, 0);
            });
        }
    }

    async function setBreedValue(speciesSelect, breedSelect, species, breed) {
        const catalog = await loadBreedsCatalog();
        if (speciesSelect && species) {
            const opts = Array.from(speciesSelect.options).map((o) => o.value);
            speciesSelect.value = opts.includes(species) ? species : "Other";
        }
        populateBreedSelect(breedSelect, (speciesSelect && speciesSelect.value) || species || "Dog", catalog, breed || "");
    }

    function getSelectedBreed(breedSelect) {
        if (!breedSelect) return "";
        if (breedSelect.value === "Other (Specify)") {
            const customInput = ensureCustomBreedInput(breedSelect);
            return customInput.value.trim();
        }
        return breedSelect.value.trim();
    }

    function initSiteWideBreedDropdowns() {
        document.querySelectorAll("select[data-breed-for]").forEach((breedSelect) => {
            const speciesId = breedSelect.dataset.breedFor;
            const speciesSelect = document.getElementById(speciesId);
            if (speciesSelect) {
                bindSpeciesBreedDropdown(speciesSelect, breedSelect);
            }
        });
    }

    document.addEventListener("DOMContentLoaded", () => {
        syncNavAccountLink();
        initSiteWideValidation();
        initSiteWideBreedDropdowns();
    });

    global.TetherApp = {
        escapeHtml,
        getToken,
        getStoredUser,
        setAuth,
        clearAuth,
        apiFetch,
        downloadReceipt,
        downloadRecordsBook,
        refreshSessionUser,
        roleDisplayName,
        renderProgressStepper,
        syncNavAccountLink,
        showBanner,
        hideBanner,
        renderStars,
        formatCurrency,
        formatDateTime,
        formatServiceType,
        loadBreedsCatalog,
        bindSpeciesBreedDropdown,
        setBreedValue,
        getSelectedBreed,
        Validators: {
            validateEmail,
            validatePhone,
            validatePasswordStrength,
            attachFormValidation,
        },
    };
})(window);
