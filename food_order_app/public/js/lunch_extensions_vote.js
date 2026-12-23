/* Isolated extension UI. It never reads or sends the legacy zalo_id value. */
(function () {
	"use strict";

	const extensionMethod = "food_order_app.lunch_extensions.requests";
	const summaryMethod = "food_order_app.lunch_extensions.statistics.get_session_summary";
	let activeUserActionsController = null;
	let activeUserRequestStatusController = null;
	let activeStatisticsController = null;
	let activeCapabilityController = null;
	let activeManagerRequestsController = null;
	let extensionPollTimer = null;
	let extensionPollInFlight = false;
	const initialVoteParams = new URLSearchParams(window.location.search);
	const productionIdentity = document.getElementById("food-order-website-session")?.dataset.verified === "1";
	const initialVoteZaloId = productionIdentity || document.currentScript?.dataset.presentation === "1"
		? null : initialVoteParams.get("zalo_id");

	function requestKey(prefix) {
		if (window.crypto && window.crypto.randomUUID) return `${prefix}-${window.crypto.randomUUID()}`;
		return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2)}-fallback`;
	}

	function voteCsrfToken() {
		const prefix = "lunch_vote_csrf=";
		return document.cookie.split(";").map((part) => part.trim()).find((part) => part.startsWith(prefix))?.slice(prefix.length) || null;
	}

	function frappeCsrfToken() {
		const token = window.frappe?.csrf_token;
		const value = typeof token === "string" ? token.trim() : "";
		return value && value !== "None" ? value : null;
	}

	function extensionHeaders(headers) {
		// Frappe validates same-origin POSTs made from an authenticated Desk/web
		// session. The Zalo-only Guest flow legitimately has no Frappe token, so
		// never publish the ``None`` sentinel or an empty header.
		const csrf = frappeCsrfToken();
		return csrf ? { ...headers, "X-Frappe-CSRF-Token": csrf } : headers;
	}

	function call(method, args) {
		// The token is readable only for the double-submit CSRF proof. Identity
		// stays in the separate HttpOnly lunch_vote_auth cookie and no URL Zalo
		// identifier is ever sent to extension APIs.
		const csrf = voteCsrfToken();
		const headers = extensionHeaders(csrf ? { "X-Lunch-Vote-CSRF": decodeURIComponent(csrf) } : {});
		// Frappe's form parser accepts JSON strings for structured arguments.
		// jQuery otherwise serializes arrays as ``field[]`` which is not the
		// extension API contract for selected Lunch Orders.
		const requestData = Object.fromEntries(Object.entries(args || {}).map(([key, value]) => [
			key,
			(Array.isArray(value) || (value && typeof value === "object")) ? JSON.stringify(value) : value,
		]));
		// The legacy Vote page ships a frappe.call variant that accepts an
		// options object but drops custom headers before jQuery. Extension
		// mutations must carry the independent Vote-session CSRF proof, so use
		// the existing same-origin jQuery transport explicitly. This wrapper
		// never changes any legacy call or its Frappe CSRF behaviour.
		if (window.$ && $.ajax) {
			return new Promise((resolve, reject) => {
				$.ajax({
					url: `/api/method/${method}`,
					type: "POST",
					data: requestData,
					headers,
					dataType: "json",
				}).done((response) => resolve(response.message)).fail((xhr) => reject(xhr));
			});
		}
		return fetch(`/api/method/${method}`, {
			method: "POST",
			credentials: "same-origin",
			headers: { ...headers, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8" },
			body: new URLSearchParams(requestData),
		}).then(async (response) => {
			const payload = await response.json();
			if (!response.ok) throw payload;
			return payload.message;
		});
	}

	function textNode(tag, value, className) {
		const node = document.createElement(tag);
		if (className) node.className = className;
		node.textContent = value == null ? "" : String(value);
		return node;
	}

	function requestTypeLabel(value) {
		return value === "Supplement" ? "Yêu cầu bổ sung"
			: value === "Cancellation" ? "Yêu cầu hủy"
			: "Không rõ";
	}

	function requestStatusLabel(value) {
		return ({
			Pending: "Chờ duyệt",
			Approved: "Đã duyệt",
			Rejected: "Đã từ chối",
			Superseded: "Không còn hiệu lực",
		})[value] || "Không rõ";
	}

	function sessionStatusLabel(value) {
		return ({
			Open: "Đang mở",
			Closed: "Đã đóng",
			Draft: "Nháp",
		})[value] || value || "—";
	}

	function auditActionLabel(value) {
		return ({
			"Supplement Requested": "Đã gửi yêu cầu bổ sung",
			"Cancellation Requested": "Đã gửi yêu cầu hủy",
			"Supplement Approved": "Đã duyệt bổ sung",
			"Cancellation Approved": "Đã duyệt hủy",
			"Supplement Rejected": "Đã từ chối bổ sung",
			"Cancellation Rejected": "Đã từ chối hủy",
			"Adjustment Undone": "Hoàn tác xử lý",
			"Cancellation Request Superseded": "Yêu cầu hủy không còn hiệu lực",
		})[value] || value || "Không rõ";
	}

	function auditOutcomeLabel(value) {
		return ({ Succeeded: "Thành công", Rejected: "Từ chối", Superseded: "Không còn hiệu lực" })[value] || "Không rõ";
	}

	function message(root, value) {
		root.appendChild(textNode("p", value, "lunch-extension-message"));
	}

	function openDialog(title, variant = "") {
		const returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
		const overlay = document.createElement("div");
		overlay.className = "lunch-extension-modal";
		overlay.setAttribute("role", "presentation");
		const dialog = document.createElement("section");
		dialog.className = "lunch-extension-dialog";
		if (variant) dialog.classList.add(variant);
		dialog.setAttribute("role", "dialog");
		dialog.setAttribute("aria-modal", "true");
		const headingId = `lunch-extension-dialog-${Date.now()}-${Math.random().toString(36).slice(2)}`;
		dialog.setAttribute("aria-labelledby", headingId);
		const head = document.createElement("div");
		head.className = "lunch-extension-dialog-head";
		const heading = textNode("h2", title, "");
		heading.id = headingId;
		const closeButton = textNode("button", "×", "lunch-extension-dialog-close");
		closeButton.type = "button";
		closeButton.setAttribute("aria-label", "Đóng");
		const body = document.createElement("div");
		body.className = "lunch-extension-dialog-body";
		const viewport = window.visualViewport;
		const fitViewport = () => {
			overlay.style.setProperty("--le-viewport-height", `${viewport.height}px`);
			overlay.style.setProperty("--le-viewport-top", `${viewport.offsetTop}px`);
		};
		const isTopmost = () => Array.from(document.querySelectorAll(".lunch-extension-modal")).at(-1) === overlay;
		const isBusy = () => Boolean(dialog.querySelector(".lunch-extension-is-loading"));
		const onKeyDown = (event) => {
			if (!isTopmost()) return;
			if (event.key === "Escape") {
				event.preventDefault();
				if (!isBusy()) close();
				return;
			}
			if (event.key !== "Tab") return;
			const focusable = Array.from(dialog.querySelectorAll(
				"button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])"
			)).filter((node) => node instanceof HTMLElement && node.getClientRects().length > 0);
			if (!focusable.length) return;
			const first = focusable[0];
			const last = focusable.at(-1);
			if (event.shiftKey && document.activeElement === first) {
				event.preventDefault();
				last.focus();
			} else if (!event.shiftKey && document.activeElement === last) {
				event.preventDefault();
				first.focus();
			}
		};
		const close = () => {
			document.removeEventListener("keydown", onKeyDown, true);
			viewport?.removeEventListener("resize", fitViewport);
			viewport?.removeEventListener("scroll", fitViewport);
			overlay.dispatchEvent(new CustomEvent("lunch-extension-dialog-closed"));
			overlay.remove();
			if (!document.querySelector(".lunch-extension-modal")) {
				document.body.classList.remove("lunch-extension-modal-open");
			}
			if (returnFocus?.isConnected) returnFocus.focus();
		};
		closeButton.addEventListener("click", () => { if (!isBusy()) close(); });
		overlay.addEventListener("click", (event) => {
			if (event.target === overlay && !isBusy()) close();
		});
		head.append(heading, closeButton);
		dialog.append(head, body);
		overlay.appendChild(dialog);
		document.body.appendChild(overlay);
		document.body.classList.add("lunch-extension-modal-open");
		if (viewport) {
			fitViewport();
			viewport.addEventListener("resize", fitViewport);
			viewport.addEventListener("scroll", fitViewport);
		}
		document.addEventListener("keydown", onKeyDown, true);
		closeButton.focus();
		return { body, close, overlay, dialog, setFooter(...children) {
			dialog.querySelector(":scope > .lunch-extension-dialog-actions")?.remove();
			if (!children.length) return;
			const footer = document.createElement("div");
			footer.className = "lunch-extension-dialog-actions";
			footer.append(...children);
			dialog.appendChild(footer);
		} };
	}

	function pinCloseButton(dialog) {
		const close = managerButton("Đóng", "lunch-extension-neutral");
		close.addEventListener("click", dialog.close);
		dialog.setFooter(close);
	}

	function clearStatisticsDock() {
		activeStatisticsController?.dispose();
		activeStatisticsController = null;
		document.querySelector(".lunch-extension-stats-dock")?.remove();
	}

	function refreshLegacyPresentationAfterFinancialMutation() {
		// The frozen Vote script keeps its rendering helpers in a private lexical
		// scope.  Calling a legacy mutation or duplicating its wallet/table logic
		// from this extension would couple two business paths.  A successful
		// extension financial transition therefore returns to the original
		// canonical Vote URL. Legacy code can rewrite the visible URL to
		// ``start_vote`` after load; reloading that rewritten URL would lose the
		// session query and make only the extension context disappear. Keeping the
		// initial display anchor is navigation only: server authentication and all
		// financial authorization are still re-evaluated on the new page load.
		// This is automatic (the user never has to press F5) and does not change
		// any legacy template, endpoint, or legacy business behaviour.
		const session = initialVoteParams.get("session");
		if (!session) {
			window.setTimeout(() => window.location.reload(), 80);
			return;
		}
		const canonicalVote = new URL("/vote", window.location.origin);
		canonicalVote.searchParams.set("session", session);
		if (initialVoteZaloId) canonicalVote.searchParams.set("zalo_id", initialVoteZaloId);
		window.setTimeout(() => window.location.assign(canonicalVote.toString()), 80);
	}

	async function refreshExtensionData() {
		if (extensionPollInFlight) return;
		extensionPollInFlight = true;
		try {
			await Promise.all([
				activeStatisticsController?.refresh(),
				activeUserActionsController?.refreshAvailability(),
				activeUserRequestStatusController?.refresh(),
				activeCapabilityController?.refresh(),
				activeManagerRequestsController?.refresh(),
			]);
		} finally {
			extensionPollInFlight = false;
		}
	}

	function stopExtensionPoll() {
		if (extensionPollTimer) window.clearInterval(extensionPollTimer);
		extensionPollTimer = null;
		extensionPollInFlight = false;
	}

	function startExtensionPoll() {
		stopExtensionPoll();
		extensionPollTimer = window.setInterval(() => {
			void refreshExtensionData();
		}, 30000);
	}

	function appendDetailTable(root, columns, rows) {
		const wrap = document.createElement("div");
		wrap.className = "lunch-extension-detail-table-wrap";
		const heading = root.querySelector(":scope > h3");
		if (root.classList.contains("lunch-extension-history-section") && heading) {
			wrap.tabIndex = 0;
			wrap.setAttribute("role", "region");
			wrap.setAttribute("aria-label", heading.textContent);
		}
		const table = document.createElement("table");
		table.className = "lunch-extension-detail-table";
		const head = document.createElement("thead");
		const headRow = document.createElement("tr");
		columns.forEach((column) => {
			const cell = textNode("th", column.label, column.numeric ? "is-number" : "");
			cell.dataset.label = column.label;
			headRow.appendChild(cell);
		});
		head.appendChild(headRow);
		const body = document.createElement("tbody");
		if (!rows.length) {
			const row = document.createElement("tr");
			const cell = textNode("td", "Chưa có dữ liệu.");
			cell.colSpan = columns.length;
			row.appendChild(cell);
			body.appendChild(row);
		} else {
			rows.forEach((entry, index) => {
				const row = document.createElement("tr");
				columns.forEach((column) => {
					const cell = document.createElement("td");
					if (column.numeric) cell.className = "is-number";
					// The desktop table remains semantic.  The mobile stylesheet uses
					// this label to turn the same authoritative row into a readable
					// vertical record without duplicating or hiding data in JavaScript.
					cell.dataset.label = column.label;
					if (column.numeric) cell.dataset.numeric = "true";
					if (column.render) cell.appendChild(column.render(entry, index));
					else setDetailCellText(cell, column.value(entry, index));
					if (!cell.textContent.trim() || cell.textContent === "—") cell.dataset.empty = "true";
					row.appendChild(cell);
				});
				body.appendChild(row);
			});
		}
		table.append(head, body);
		wrap.appendChild(table);
		root.appendChild(wrap);
	}

	function openMonthlyStatistics(session) {
		// This is navigation only.  Authorization for the report page and its
		// API is re-evaluated from the server-issued Vote/Frappe session.
		const target = new URL("/lunch_extension_statistics", window.location.origin);
		target.searchParams.set("session", session);
		if (initialVoteZaloId) {
			target.searchParams.set("zalo_id", initialVoteZaloId);
			// Legacy Vote may replace its displayed URL after its own API calls.
			// Restore only this extension navigation anchor so the protected QA
			// report can verify its canonical same-origin Vote referrer.
			const canonicalVote = new URL("/vote", window.location.origin);
			canonicalVote.searchParams.set("session", session);
			canonicalVote.searchParams.set("zalo_id", initialVoteZaloId);
			window.history.replaceState(window.history.state, "", canonicalVote.toString());
		}
		window.location.assign(target.toString());
	}

	function renderStatisticsDock(root, summary, capability, session) {
		const dockStateKey = `lunch-extension-statistics-open:${session}`;
		let savedState;
		try { savedState = window.sessionStorage.getItem(dockStateKey); } catch (error) { /* optional UI state */ }
		clearStatisticsDock();
		const dock = document.createElement("section");
		dock.className = "lunch-extension-stats-dock";
		dock.dataset.testid = "statistics-dock";
		const toggle = document.createElement("button");
		toggle.type = "button";
		toggle.className = "lunch-extension-stats-toggle";
		toggle.setAttribute("aria-expanded", "false");
		toggle.setAttribute("aria-label", "Mở thống kê buổi ăn");
		const toggleTitle = textNode("span", "Thống kê buổi ăn", "lunch-extension-stats-toggle-title");
		const toggleLabel = textNode("span", "Tổng số suất ăn", "lunch-extension-stats-toggle-label");
		const toggleTotal = textNode("strong", "—", "lunch-extension-stats-toggle-total");
		const toggleArrow = textNode("span", "⌄", "lunch-extension-stats-toggle-arrow");
		toggleArrow.setAttribute("aria-hidden", "true");
		const toggleControlLabel = textNode("span", "Mở rộng", "lunch-extension-stats-toggle-control-label");
		const summaryRow = document.createElement("span");
		summaryRow.className = "lunch-extension-stats-summary-row";
		summaryRow.append(toggleLabel, toggleTotal);
		const header = document.createElement("div");
		header.className = "lunch-extension-stats-header";
		const closeButton = textNode("button", "×", "lunch-extension-stats-close");
		closeButton.type = "button";
		closeButton.setAttribute("aria-label", "Ẩn khung thống kê buổi ăn");
		header.append(toggleTitle, closeButton, summaryRow);
		toggle.append(toggleControlLabel, toggleArrow);
		const reopen = textNode("button", "Thống kê", "lunch-extension-stats-reopen");
		reopen.type = "button";
		reopen.setAttribute("aria-controls", "lunch-extension-stats-header");
		header.id = "lunch-extension-stats-header";
		const card = document.createElement("section");
		card.className = "lunch-extension-stats-card";
		card.id = "lunch-extension-stats-card";
		toggle.setAttribute("aria-controls", card.id);
		const statistics = document.createElement("div");
		statistics.className = "lunch-extension-stats";
		const baseMetrics = [
			["Số người đăng ký", "distinct_users"],
			["Đăng ký 1 suất", "one_serving_users"],
			["Đăng ký từ 2 suất", "two_or_more_serving_users"],
		];
		let metrics = [];
		const metricValues = [];
		const metricsFor = (values) => baseMetrics.concat(values?.show_after_cutoff_adjustments ? [
			["Số suất bổ sung sau hạn", "after_cutoff_supplement_servings"],
			["Số suất hủy sau hạn", "after_cutoff_cancellation_servings"],
		] : []);
		const renderMetrics = (values) => {
			metrics = metricsFor(values);
			metricValues.length = 0;
			statistics.replaceChildren();
			metrics.forEach(([label]) => {
				const stat = document.createElement("div");
				stat.className = "lunch-extension-stat";
				const value = textNode("strong", "—", "");
				stat.append(textNode("span", label, ""), value);
				metricValues.push(value);
				statistics.appendChild(stat);
			});
		};
		const applySummary = (nextSummary) => {
			const values = nextSummary || {};
			toggleTotal.textContent = values.total_servings == null ? "—" : String(values.total_servings);
			const nextMetrics = metricsFor(values);
			if (nextMetrics.map((item) => item[1]).join("|") !== metrics.map((item) => item[1]).join("|")) renderMetrics(values);
			metrics.forEach(([, key], index) => {
				metricValues[index].textContent = values[key] == null ? "—" : String(values[key]);
			});
		};
		renderMetrics(summary);
		applySummary(summary);
		card.appendChild(statistics);
		if (capability && capability.can_manage) {
			const detail = textNode("button", "Xem thêm thống kê", "lunch-extension-statistics-link");
			detail.type = "button";
			detail.addEventListener("click", () => { openMonthlyStatistics(session); });
			card.appendChild(detail);
		}
		let state = "summary";
		const setState = (next) => {
			state = next;
			const open = state === "expanded";
			const closed = state === "closed";
			dock.classList.toggle("is-open", open);
			dock.classList.toggle("is-closed", closed);
			header.hidden = toggle.hidden = closed;
			reopen.hidden = !closed;
			toggle.setAttribute("aria-expanded", String(open));

			toggle.setAttribute("aria-label", open ? "Thu gọn thống kê buổi ăn" : "Mở rộng thống kê buổi ăn");
			toggleControlLabel.textContent = open ? "Thu gọn" : "Mở rộng";
			toggleArrow.textContent = open ? "⌃" : "⌄";
		};
		const remember = (value) => {
			try { window.sessionStorage.setItem(dockStateKey, value); } catch (error) { /* optional UI state */ }
		};
		toggle.addEventListener("click", () => {
			setState(state === "expanded" ? "summary" : "expanded");
			remember(state === "expanded" ? "true" : "false");
		});
		closeButton.addEventListener("click", () => {
			setState("closed");
			remember("closed");
			reopen.focus();
		});
		reopen.addEventListener("click", () => {
			setState("summary");
			remember("false");
			toggle.focus();
		});
		dock.append(header, card, toggle, reopen);
		let compact;
		let frame = 0;
		const brandHeader = document.querySelector(".vnpt-header-main");
		const placeViewportDock = () => {
			const brandBottom = brandHeader?.getBoundingClientRect().bottom || 0;
			const viewportHeight = window.visualViewport?.height || window.innerHeight;
			const viewportWidth = window.visualViewport?.width || window.innerWidth;
			const footer = document.querySelector(".vnpt-footer-wrapper");
			const footerTop = footer && getComputedStyle(footer).position === "fixed"
				? footer.getBoundingClientRect().top : viewportHeight;
			const bottom = Math.min(viewportHeight, footerTop > 0 ? footerTop : viewportHeight) - 8;
			const nextCompact = viewportWidth <= 768 || viewportHeight < 460;
			if (nextCompact && (compact === false || (compact === undefined && savedState == null))) setState("closed");
			compact = nextCompact;
			const top = Math.max(8, Math.min(Math.round(brandBottom + 8), bottom - (state === "closed" ? 44 : 108)));
			dock.style.setProperty("--lunch-extension-dock-top", `${top}px`);
			const room = bottom - top;
			dock.style.setProperty("--lunch-extension-dock-height", `${Math.max(44, room)}px`);
			if (!nextCompact && room < 200 && state === "expanded") setState("summary");
		};
		const schedulePlacement = () => {
			if (frame) return;
			frame = window.requestAnimationFrame(() => {
				frame = 0;
				placeViewportDock();
			});
		};
		document.body.appendChild(dock);
		setState(savedState === "true" ? "expanded" : savedState === "false" ? "summary" : "closed");
		placeViewportDock();
		// The verified greeting can arrive after the dock mounts and wrap the brand header.
		const headerResize = brandHeader && window.ResizeObserver ? new ResizeObserver(placeViewportDock) : null;
		headerResize?.observe(brandHeader);
		window.addEventListener("resize", schedulePlacement, { passive: true });
		window.addEventListener("scroll", schedulePlacement, { passive: true, capture: true });
		window.visualViewport?.addEventListener("resize", schedulePlacement);
		const refresh = async () => {
			try {
				const response = await call(summaryMethod, { session });
				if (response && response.success) applySummary(response.data);
			} catch (error) {
				// Keep the latest confirmed values visible until the next refresh.
			}
		};
		const onVoteStatus = (event) => {
			if (event.detail?.session === session) void refresh();
		};
		window.addEventListener("food-order-app:vote-status", onVoteStatus);
		activeStatisticsController = {
			refresh,
			dispose: () => {
				headerResize?.disconnect();
				window.removeEventListener("food-order-app:vote-status", onVoteStatus);
				window.removeEventListener("resize", schedulePlacement);
				window.removeEventListener("scroll", schedulePlacement, true);
				window.visualViewport?.removeEventListener("resize", schedulePlacement);
				window.cancelAnimationFrame(frame);
			},
		};
	}

	function clearUserActions() {
		activeUserActionsController?.dispose();
		activeUserActionsController = null;
		document.getElementById("lunch-extension-user-actions")?.remove();
		const host = document.getElementById("lunch-extension-action-host");
		if (host) host.hidden = true;
	}

	function clearUserRequestStatus() {
		activeUserRequestStatusController?.dispose();
		activeUserRequestStatusController = null;
		document.getElementById("lunch-extension-user-request-status")?.remove();
	}

	function clearCapabilityController() {
		activeCapabilityController?.dispose();
		activeCapabilityController = null;
	}

	function clearManagerRequestsController() {
		activeManagerRequestsController?.dispose();
		activeManagerRequestsController = null;
	}

	function setButtonLoading(button, loading, loadingLabel = "Đang xử lý…") {
		if (!button) return;
		if (loading) {
			if (!Object.prototype.hasOwnProperty.call(button.dataset, "lunchExtensionOriginalLabel")) {
				button.dataset.lunchExtensionOriginalLabel = button.textContent || "";
			}
			button.textContent = loadingLabel;
			button.disabled = true;
			button.setAttribute("aria-busy", "true");
			button.classList.add("lunch-extension-is-loading");
			return;
		}
		if (Object.prototype.hasOwnProperty.call(button.dataset, "lunchExtensionOriginalLabel")) {
			button.textContent = button.dataset.lunchExtensionOriginalLabel;
			delete button.dataset.lunchExtensionOriginalLabel;
		}
		button.removeAttribute("aria-busy");
		button.classList.remove("lunch-extension-is-loading");
	}

	function bindRequestSubmission({ submit, form, method, keyPrefix, getArguments, closeDialog, refresh }) {
		const initialLabel = submit.textContent;
		let attempt = null;
		let controls = [];
		submit.addEventListener("click", async () => {
			if (submit.disabled) return;
			const wasUnconfirmed = Boolean(attempt);
			if (!attempt) {
				const args = getArguments();
				if (!args) return;
				attempt = { ...args, idempotency_key: requestKey(keyPrefix) };
				controls = Array.from(form.querySelectorAll("input, textarea"), (control) => ({
					control, disabled: control.disabled,
				}));
				controls.forEach(({ control }) => { control.disabled = true; });
			}
			setButtonLoading(submit, true, "Đang gửi yêu cầu…");
			let confirmed = false;
			let retry = false;
			try {
				const result = await call(`${extensionMethod}.${method}`, attempt);
				confirmed = result?.success === true;
				retry = !confirmed;
			} catch (error) {
				// A server validation or permission response guarantees rejection.
				// Transport errors can arrive after the original transaction committed.
				retry = wasUnconfirmed || ![400, 401, 403, 404, 405, 417, 422].includes(error?.status);
			} finally {
				setButtonLoading(submit, false);
				submit.disabled = false;
			}
			if (confirmed) {
				closeDialog();
				await refresh().catch(() => {});
				return;
			}
			if (!retry) {
				attempt = null;
				controls.forEach(({ control, disabled }) => { control.disabled = disabled; });
			}
			submit.textContent = retry ? "Gửi lại" : initialLabel;
			setFormMessage(form, retry
				? "Chưa nhận được xác nhận. Gửi lại sẽ dùng cùng yêu cầu. Hãy kiểm tra lịch sử trước khi mở yêu cầu mới."
				: "Máy chủ từ chối yêu cầu. Vui lòng kiểm tra thông tin và thử lại.");
		});
	}

	function setFormMessage(root, value, isError = true) {
		let notice = root.querySelector(".lunch-extension-form-message");
		if (!notice) {
			notice = document.createElement("p");
			notice.className = "lunch-extension-form-message";
			root.appendChild(notice);
		}
		notice.classList.toggle("is-error", isError);
		notice.textContent = value;
	}

	function clearInlineValidation(anchor, control) {
		if (!anchor) return;
		anchor.classList.remove("is-invalid");
		anchor.querySelector(".lunch-extension-inline-error")?.remove();
		if (control) {
			control.removeAttribute("aria-invalid");
			control.removeAttribute("aria-describedby");
		}
	}

	function setInlineValidation(anchor, control, value) {
		if (!anchor) return;
		let error = anchor.querySelector(".lunch-extension-inline-error");
		if (!error) {
			error = textNode("span", "", "lunch-extension-inline-error");
			error.setAttribute("role", "alert");
			// A long order picker has its own scroll area.  Showing its validation
			// before the choices keeps the explanation visible when focus returns
			// to the first checkbox on a phone.
			if (anchor.matches?.(".lunch-extension-user-orders, .lunch-extension-orders")) anchor.prepend(error);
			else anchor.appendChild(error);
		}
		anchor.classList.add("is-invalid");
		if (control) {
			control.setAttribute("aria-invalid", "true");
			error.id ||= `lunch-extension-error-${requestKey("field")}`;
			control.setAttribute("aria-describedby", error.id);
		}
		error.textContent = value;
	}

	function focusFirstInvalid(items) {
		const first = items.find(Boolean);
		if (!first) return;
		const focusTarget = first.matches?.("input, select, textarea, button")
			? first
			: first.querySelector?.("input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled])");
		if (focusTarget?.getClientRects().length) focusTarget.focus({ preventScroll: false });
		else first.scrollIntoView?.({ block: "nearest" });
	}

	function revealDialogRows(list) {
		const body = list.closest(".lunch-extension-dialog-body");
		if (body) body.scrollTop += list.getBoundingClientRect().top - body.getBoundingClientRect().top;
	}

	function displayMealDate(value) {
		const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})$/);
		return match ? `${match[3]}/${match[2]}/${match[1]}` : (value || "");
	}

	function displayDateTime(value) {
		const match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}:\d{2})/);
		return match ? `${match[3]}/${match[2]}/${match[1]} ${match[4]}` : (value || "");
	}

	function formatMoney(value) {
		return `${Number(value || 0).toLocaleString("vi-VN")} VNĐ`;
	}

	function setDetailCellText(cell, value) {
		const text = String(value ?? "");
		const dateTime = /^(\d{2}\/\d{2}\/\d{4}) (\d{2}:\d{2})$/.exec(text);
		if (dateTime && ["Gửi lúc", "Xử lý lúc", "Thời điểm", "Thời điểm xử lý"].includes(cell.dataset.label)) {
			cell.append(textNode("span", dateTime[1], "lunch-extension-date-part"), " ", dateTime[2]);
		} else {
			cell.textContent = text;
		}
	}

	function historyFinancialSummary(row) {
		const summary = row?.financial_summary || {};
		const amount = Number(summary.amount || 0);
		if (summary.kind === "debit" && amount > 0) return `Đã trừ ${formatMoney(amount)}`;
		if (summary.kind === "refund" && amount > 0) return `Đã hoàn ${formatMoney(amount)}`;
		return "—";
	}

	function fieldCaption(value, required = false) {
		const label = textNode("span", value);
		if (required) label.append(textNode("span", " *", "lunch-extension-required"));
		return label;
	}

	function statusBadge(value, label) {
		return textNode("span", label || requestStatusLabel(value), `lunch-extension-status-badge is-${String(value || "").toLowerCase()}`);
	}

	function renderUserActions(root, session, refresh, canUseExtensionRequests) {
		clearUserActions();
		if (!root) return;
		const host = document.getElementById("lunch-extension-action-host");
		if (!host) return;
		const actions = document.createElement("div");
		actions.className = "lunch-extension-user-actions";
		actions.id = "lunch-extension-user-actions";
		const supplement = textNode("button", "Yêu cầu bổ sung", "lunch-extension-action");
		supplement.type = "button";
		supplement.dataset.testid = "open-supplement-request";
		supplement.addEventListener("click", async () => {
			if (supplement.disabled) return;
			const dialog = openDialog("Yêu cầu bổ sung");
			await renderSupplement(dialog, session, refresh);
		});
		const cancellation = textNode("button", "Yêu cầu hủy sau hạn", "lunch-extension-action");
		cancellation.type = "button";
		cancellation.dataset.testid = "open-cancellation-request";
		cancellation.addEventListener("click", async () => {
			if (cancellation.disabled) return;
			const dialog = openDialog("Yêu cầu hủy sau hạn");
			await renderCancellation(dialog, session, refresh);
		});
		// Conditional rendering, rather than disabled placeholders, prevents the
		// extension from stretching the frozen Vote toolbar when no new action is
		// genuinely available.
		actions.hidden = true;
		actions.append(supplement, cancellation);
		// The dedicated, feature-gated host sits between the original wallet
		// and history groups. Legacy buttons, handlers and sizes stay untouched.
		host.appendChild(actions);

		const controller = {
			disposed: false,
			extensionRequestsAllowed: Boolean(canUseExtensionRequests),
			availabilityKnown: false,
			cancellableOrders: [],
			supplementKnown: false,
			supplementAllowed: false,
			supplementSessionStatus: null,
		};

		const applyState = () => {
			if (controller.disposed) return;
			const hasCancellableOrders = controller.cancellableOrders.length > 0;
			const canRequestCancellation = Boolean(
				controller.extensionRequestsAllowed
				&& controller.availabilityKnown
				&& hasCancellableOrders
			);
			const canRequestSupplement = Boolean(
				controller.extensionRequestsAllowed
				&& controller.supplementKnown
				&& controller.supplementAllowed
			);
			supplement.hidden = !canRequestSupplement;
			cancellation.hidden = !canRequestCancellation;
			actions.hidden = !canRequestSupplement && !canRequestCancellation;
			host.hidden = actions.hidden;
		};

		const refreshAvailability = async () => {
			if (!controller.extensionRequestsAllowed) {
				controller.availabilityKnown = false;
				controller.cancellableOrders = [];
				controller.supplementKnown = false;
				controller.supplementAllowed = false;
				controller.supplementSessionStatus = null;
				applyState();
				return;
			}
			try {
				const rows = await call(`${extensionMethod}.get_my_cancellable_orders`, { session });
				if (controller.disposed) return;
				controller.cancellableOrders = Array.isArray(rows) ? rows : [];
				controller.availabilityKnown = true;
			} catch (error) {
				if (controller.disposed) return;
				controller.cancellableOrders = [];
				controller.availabilityKnown = false;
			}
			try {
				const capability = await call(`${extensionMethod}.get_my_session_request_capability`, { session });
				if (controller.disposed) return;
				controller.supplementKnown = Boolean(capability && capability.success && capability.session === session);
				controller.supplementAllowed = Boolean(capability && capability.can_request_supplement);
				controller.supplementSessionStatus = capability?.session_status || null;
			} catch (error) {
				if (controller.disposed) return;
				controller.supplementKnown = false;
				controller.supplementAllowed = false;
				controller.supplementSessionStatus = null;
			}
			applyState();
		};
		const onVoteStatus = (event) => {
			if (!event.detail || event.detail.session !== session) return;
			if (controller.extensionRequestsAllowed) void refreshAvailability();
		};
		window.addEventListener("food-order-app:vote-status", onVoteStatus);
		controller.dispose = () => {
			controller.disposed = true;
			window.removeEventListener("food-order-app:vote-status", onVoteStatus);
		};
		controller.refreshAvailability = refreshAvailability;
		activeUserActionsController = controller;
		applyState();
		if (controller.extensionRequestsAllowed) void refreshAvailability();
	}

	async function loadMenu(session) {
		const payload = await call(`${extensionMethod}.get_session_menu_items`, { session });
		if (!payload || !payload.success || !Array.isArray(payload.data)) throw new Error("Menu unavailable");
		return payload;
	}

	async function renderSupplement({ body: root, close: closeDialog, setFooter }, session, refresh) {
		const form = document.createElement("div");
		form.className = "lunch-extension-form";
		form.dataset.testid = "user-supplement";
		const quantity = document.createElement("input");
		quantity.type = "number";
		quantity.dataset.testid = "user-supplement-quantity";
		quantity.min = "1";
		quantity.max = "50";
		quantity.value = "1";
		const submit = textNode("button", "Gửi yêu cầu", "lunch-extension-action");
		submit.type = "button";
		const quantityField = document.createElement("label");
		quantityField.className = "lunch-extension-dialog-field";
		quantityField.append(fieldCaption("Số suất bổ sung (1–50)", true), quantity);
		quantity.setAttribute("aria-required", "true");
		form.appendChild(quantityField);
		root.appendChild(form);
		setFooter(submit);
		let menuItem = null;
		let menuInfo = null;
		quantity.addEventListener("input", () => clearInlineValidation(quantityField, quantity));
		function getArguments() {
			if (!menuItem) {
				setInlineValidation(menuInfo || form, null, "Chưa xác định được món ăn hợp lệ của phiên.");
				focusFirstInvalid([menuInfo || form]);
				return;
			}
			const count = Number(quantity.value);
			if (!Number.isInteger(count) || count < 1 || count > 50) {
				setInlineValidation(quantityField, quantity, !quantity.value.trim() && !quantity.validity.badInput ? "Vui lòng nhập số suất bổ sung." : "Số suất ăn phải là số nguyên từ 1 đến 50.");
				focusFirstInvalid([quantity]);
				return;
			}
			clearInlineValidation(quantityField, quantity);
			return { session, menu_item: menuItem, quantity: count };
		}
		bindRequestSubmission({
			submit, form, method: "submit_supplement_request", keyPrefix: "supplement",
			getArguments, closeDialog, refresh,
		});

		try {
			const menuPayload = await loadMenu(session);
			const menu = menuPayload.data;
			const sessionInfo = textNode(
				"p",
				`Phiên: ${menuPayload.session_name || "Buổi ăn"} · Ngày ăn ${displayMealDate(menuPayload.meal_date) || "—"}`,
				"lunch-extension-session-info"
			);
			form.insertBefore(sessionInfo, quantityField);
			menuInfo = sessionInfo;
			if (menu.length === 1) {
				clearInlineValidation(form, null);
				menuItem = menu[0].name;
				// The one eligible menu item remains the submitted menu_item.
				// The user requests a quantity for the session, not a menu choice.
			}
			else if (menu.length > 1) {
				menuInfo.textContent = "Chọn món ăn cần bổ sung trong phiên.";
				const menuSelect = document.createElement("select");
				menuSelect.dataset.testid = "user-supplement-menu";
				menuSelect.appendChild(new Option("Chọn món ăn", ""));
				menu.forEach((item) => {
					menuSelect.appendChild(new Option(
						`${item.item_name || "Suất ăn"} · ${formatMoney(item.price)}`,
						item.name,
					));
				});
				const menuField = document.createElement("label");
				menuField.className = "lunch-extension-dialog-field";
				menuField.append(fieldCaption("Món ăn cần bổ sung", true), menuSelect);
				menuSelect.setAttribute("aria-required", "true");
				menuSelect.addEventListener("change", () => {
					menuItem = menuSelect.value || null;
					clearInlineValidation(menuField, menuSelect);
				});
				form.insertBefore(menuField, quantityField);
			} else {
				menuInfo.textContent = "Không có món ăn hợp lệ cho phiên này.";
			}
		} catch (error) {
			menuInfo = textNode("p", "Không xác định được món ăn của phiên. Chức năng đăng ký cũ không bị ảnh hưởng.", "lunch-extension-session-info");
			form.insertBefore(menuInfo, quantityField);
		}
	}

	function hasDistinctDishNames(rows) {
		return new Set(rows.map((row) => row.item_name?.trim()).filter(Boolean)).size > 1;
	}

	async function renderCancellation({ body: root, close: closeDialog, setFooter }, session, refresh) {
		const form = document.createElement("div");
		form.className = "lunch-extension-form";
		form.dataset.testid = "user-cancellation";
		const orders = document.createElement("div");
		orders.className = "lunch-extension-user-orders";
		const reason = document.createElement("textarea");
		reason.dataset.testid = "user-cancellation-reason";
		reason.placeholder = "Nhập lý do hủy đăng ký...";
		const submit = textNode("button", "Gửi yêu cầu hủy", "lunch-extension-action");
		submit.type = "button";
		form.appendChild(orders);
		const reasonField = document.createElement("label");
		reasonField.className = "lunch-extension-dialog-field";
		reasonField.append(fieldCaption("Lý do hủy đăng ký", true), reason);
		reason.setAttribute("aria-required", "true");
		form.appendChild(reasonField);
		root.appendChild(form);
		setFooter(submit);
		reason.addEventListener("input", () => clearInlineValidation(reasonField, reason));
		let ordersAvailable = false;
		function getArguments() {
			if (!ordersAvailable) {
				setInlineValidation(orders, null, "Hiện chưa có đơn ăn hợp lệ để gửi yêu cầu hủy sau hạn.");
				focusFirstInvalid([orders]);
				return;
			}
			const selected = Array.from(orders.querySelectorAll("input:checked")).map((node) => node.value);
			if (!selected.length) {
				setInlineValidation(orders, null, "Vui lòng chọn ít nhất một suất ăn cần hủy.");
				focusFirstInvalid([orders]);
				return;
			}
			if (!reason.value.trim()) {
				setInlineValidation(reasonField, reason, "Vui lòng nhập lý do hủy.");
				focusFirstInvalid([reason]);
				return;
			}
			clearInlineValidation(orders, null);
			clearInlineValidation(reasonField, reason);
			return { session, lunch_orders: selected, reason: reason.value.trim() };
		}
		bindRequestSubmission({
			submit, form, method: "submit_cancellation_request", keyPrefix: "cancellation",
			getArguments, closeDialog, refresh,
		});

		try {
			const rows = await call(`${extensionMethod}.get_my_cancellable_orders`, { session });
			if (!rows || !rows.length) throw new Error("No cancellable order");
			ordersAvailable = true;
			const showDish = hasDistinctDishNames(rows);
			form.insertBefore(fieldCaption("Chọn suất cần hủy", true), orders);
			rows.forEach((row) => {
				const label = document.createElement("label");
				label.className = "lunch-extension-order-choice";
				const checkbox = document.createElement("input");
				checkbox.type = "checkbox";
				checkbox.value = row.name;
				checkbox.addEventListener("change", () => clearInlineValidation(orders, null));
				const details = document.createElement("span");
				details.className = "lunch-extension-order-choice-details";
				const ordinal = orders.querySelectorAll("input[type='checkbox']").length + 1;
				const title = row.session_name || "Phiên đăng ký";
				details.appendChild(textNode("strong", `Suất ${ordinal} · ${title}`));
				if (showDish && row.item_name) details.appendChild(textNode("span", row.item_name));
				const meta = [
					row.meal_date ? `Ngày ăn ${displayMealDate(row.meal_date)}` : "",
					row.created_at ? `Đăng ký ${displayDateTime(row.created_at)}` : "",
				].filter(Boolean).join(" · ");
				if (meta) details.appendChild(textNode("span", meta));
				label.append(checkbox, details);
				orders.appendChild(label);
			});
		} catch (error) {
			orders.replaceChildren(textNode("p", "Hiện chưa có đơn ăn hợp lệ để gửi yêu cầu hủy sau hạn.", "lunch-extension-message"));
		}
	}

	function renderUserRequestStatusCompact(root, session, canUseExtensionRequests) {
		clearUserRequestStatus();
		if (!canUseExtensionRequests) return;
		const status = document.createElement("section");
		status.id = "lunch-extension-user-request-status";
		status.className = "lunch-extension-user-request-status";
		const controller = { disposed: false };
		const openDetails = async (type) => {
			const dialog = openDialog(type === "Supplement" ? "Chi tiết yêu cầu bổ sung" : "Chi tiết yêu cầu hủy sau hạn", "is-wide");
			pinCloseButton(dialog);
			let requestedPage = 1;
			let pageSize = 10;
			const render = async (page = requestedPage) => {
				requestedPage = page;
				dialog.body.scrollTop = 0;
				dialog.body.replaceChildren(textNode("p", "Đang tải chi tiết…", "lunch-extension-message"));
				try {
					const payload = await call(`${extensionMethod}.get_my_adjustment_requests`, { session, request_type: type, page, page_size: pageSize });
					const records = payload?.data || [];
					const pager = payload?.pagination || {};
					dialog.body.replaceChildren();
					appendDetailTable(dialog.body, [
						{ label: "STT", value: (_row, index) => (Number(pager.page || 1) - 1) * Number(pager.page_size || pageSize) + index + 1 },
						{ label: "Ngày ăn", value: (row) => displayMealDate(row.meal_date) || "—" },
						{ label: "Phiên", value: (row) => row.session_name || "—" },
						{ label: "Số suất", numeric: true, value: (row) => row.quantity || 0 },
						{ label: "Gửi lúc", value: (row) => displayDateTime(row.requested_at) || "—" },
						{ label: "Trạng thái", render: (row) => textNode("span", row.status_label || requestStatusLabel(row.status), `lunch-extension-status-badge is-${String(row.status || "").toLowerCase()}`) },
						{ label: "Lý do", value: (row) => row.reason || "—" },
						{ label: "Người xử lý", value: (row) => row.processor_name || "—" },
						{ label: "Xử lý lúc", value: (row) => displayDateTime(row.processed_at) || "—" },
						{ label: "Kết quả", value: (row) => [row.rejection_reason || row.result_summary, row.has_undo && "Đã hoàn tác quyết định trước"].filter(Boolean).join(" · ") || "—" },
					], records);
					const filteredCount = Number(payload?.summary?.[type]?.total || 0);
					if (filteredCount > records.length && pager.total_pages > 1) {
						const note = textNode("p", "Danh sách được chia trang theo toàn bộ yêu cầu của bạn trong buổi ăn.", "lunch-extension-message");
						dialog.body.appendChild(note);
					}
					dialog.body.append(
						createServerPager(pager, pageSize, (nextPage) => { void render(nextPage); }, (nextSize) => { pageSize = nextSize; void render(1); }, "yêu cầu của bạn"),
					);
				} catch (error) {
					dialog.body.replaceChildren(textNode("p", "Không thể tải chi tiết yêu cầu. Vui lòng thử lại.", "lunch-extension-form-message"));
				}
			};
			await render();
		};
		const refresh = async () => {
			try {
				const payload = await call(`${extensionMethod}.get_my_adjustment_requests`, { session, page: 1, page_size: 10 });
				if (controller.disposed) return;
				const summary = payload?.summary || {};
				status.replaceChildren();
				if (!Object.values(summary).some((group) => Number(group?.total || 0) > 0)) {
					status.remove();
					return;
				}
				status.appendChild(textNode("strong", "Yêu cầu của bạn", "lunch-extension-status-heading"));
				["Supplement", "Cancellation"].forEach((type) => {
					const group = summary[type] || { total: 0, statuses: {} };
					if (!Number(group.total || 0)) return;
					const row = document.createElement("div");
					row.className = "lunch-extension-request-summary-row lunch-extension-personal-request-group";
					const copy = document.createElement("div");
					copy.className = "lunch-extension-request-summary-copy";
					const label = type === "Supplement" ? "Yêu cầu bổ sung" : "Yêu cầu hủy sau hạn";
					copy.append(textNode("strong", label));
					const badges = document.createElement("div");
					badges.className = "lunch-extension-status-badges";
					["Pending", "Approved", "Rejected", "Superseded"].forEach((state) => {
						const count = Number(group.statuses?.[state] || 0);
						if (count) badges.appendChild(textNode("span", `${count} ${requestStatusLabel(state).toLowerCase()}`, `lunch-extension-status-badge is-${state.toLowerCase()}`));
					});
					copy.appendChild(badges);
					const button = managerButton("Xem chi tiết", "lunch-extension-outline");
					button.dataset.testid = type === "Supplement" ? "user-supplement-details" : "user-cancellation-details";
					button.addEventListener("click", () => { void openDetails(type); });
					row.append(copy, button);
					status.appendChild(row);
				});
				if (!status.isConnected) root.appendChild(status);
			} catch (error) {
				// The personal request summary is supplementary only. Legacy Vote
				// remains usable while a read-only extension refresh is retried.
			}
		};
		controller.refresh = refresh;
		controller.dispose = () => { controller.disposed = true; status.remove(); };
		activeUserRequestStatusController = controller;
		void refresh();
	}

	function managerField(label, control) {
		const wrapper = document.createElement("label");
		wrapper.className = "lunch-extension-manager-field";
		const required = label.endsWith(" *");
		wrapper.appendChild(fieldCaption(required ? label.slice(0, -2) : label, required));
		if (required) control.setAttribute("aria-required", "true");
		wrapper.appendChild(control);
		return wrapper;
	}

	function managerButton(label, className = "lunch-extension-action") {
		const button = textNode("button", label, className);
		button.type = "button";
		return button;
	}

	const extensionPageSizes = [10, 20, 50, 100, 200, 500];

	function createServerPager(pageInfo, pageSize, onNavigate, onPageSize, title = "Danh sách") {
		// Every data dialog passes this pager's page/page_size straight back to
		// its read API.  It is deliberately not a client-side slice of an
		// already-loaded result set.
		const pager = pageInfo || {};
		const page = Math.max(1, Number(pager.page) || 1);
		const totalPages = Math.max(1, Number(pager.total_pages) || 1);
		const totalRecords = Math.max(0, Number(pager.total_records) || 0);
		const currentSize = extensionPageSizes.includes(Number(pageSize)) ? Number(pageSize) : 20;
		const first = totalRecords ? ((page - 1) * currentSize) + 1 : 0;
		const last = totalRecords ? Math.min(totalRecords, first + currentSize - 1) : 0;
		const controls = document.createElement("div");
		controls.className = "lunch-extension-server-pager";
		controls.setAttribute("aria-label", `Phân trang ${title}`);
		if (totalRecords <= 1) { controls.hidden = true; return controls; }
		controls.appendChild(textNode("p", `${first}–${last} / ${totalRecords} bản ghi`, "lunch-extension-pagination-summary"));

		const sizeLabel = document.createElement("label");
		sizeLabel.className = "lunch-extension-pagination-size";
		sizeLabel.appendChild(textNode("span", "Hiển thị"));
		const size = document.createElement("select");
		extensionPageSizes.forEach((value) => {
			const option = document.createElement("option");
			option.value = String(value);
			option.textContent = String(value);
			option.selected = value === currentSize;
			size.appendChild(option);
		});
		size.addEventListener("change", () => onPageSize(Number(size.value)));
		sizeLabel.append(size, textNode("span", "dòng"));
		if (totalPages <= 1) { controls.appendChild(sizeLabel); return controls; }

		const navigation = document.createElement("div");
		navigation.className = "lunch-extension-pagination-navigation";
		const firstButton = managerButton("Đầu", "lunch-extension-neutral");
		const previous = managerButton("Trước", "lunch-extension-neutral");
		const next = managerButton("Sau", "lunch-extension-neutral");
		const lastButton = managerButton("Cuối", "lunch-extension-neutral");
		firstButton.disabled = previous.disabled = firstButton.hidden = previous.hidden = page <= 1;
		next.disabled = lastButton.disabled = next.hidden = lastButton.hidden = page >= totalPages;
		firstButton.addEventListener("click", () => onNavigate(1));
		previous.addEventListener("click", () => onNavigate(Math.max(1, page - 1)));
		next.addEventListener("click", () => onNavigate(Math.min(totalPages, page + 1)));
		lastButton.addEventListener("click", () => onNavigate(totalPages));
		const pageLabel = document.createElement("label");
		pageLabel.className = "lunch-extension-pagination-page";
		pageLabel.append(textNode("span", "Trang"));
		const pageInput = document.createElement("input");
		pageInput.type = "number";
		pageInput.min = "1";
		pageInput.max = String(totalPages);
		pageInput.value = String(page);
		pageInput.inputMode = "numeric";
		pageInput.setAttribute("aria-label", `Nhập số trang của ${title}`);
		pageInput.addEventListener("keydown", (event) => {
			if (event.key !== "Enter") return;
			event.preventDefault();
			const requested = Number(pageInput.value);
			if (!Number.isInteger(requested) || requested < 1 || requested > totalPages) {
				pageInput.value = String(page);
				return;
			}
			onNavigate(requested);
		});
		pageLabel.append(pageInput, textNode("span", `/ ${totalPages}`));
		navigation.append(firstButton, previous, next, lastButton);
		controls.append(sizeLabel, pageLabel, navigation);
		return controls;
	}

	function confirmationDetails(entries, selectedRows = []) {
		const wrap = document.createElement("div");
		wrap.className = "lunch-extension-confirmation-details";
		const list = document.createElement("dl");
		entries.filter((entry) => entry && entry[1] != null && String(entry[1]).trim()).forEach(([label, value]) => {
			list.append(textNode("dt", label), textNode("dd", value));
		});
		wrap.appendChild(list);
		if (selectedRows.length) {
			const heading = textNode("strong", selectedRows.length > 1 ? "Danh sách yêu cầu đã chọn" : "Thông tin yêu cầu sẽ xử lý", "lunch-extension-confirmation-list-title");
			const selected = document.createElement("ul");
			selected.className = "lunch-extension-confirmation-list";
			selectedRows.forEach((row) => {
				const person = row.full_name || row.real_name || "Người dùng";
				const meal = displayMealDate(row.meal_date) || "Ngày ăn chưa xác định";
				const sessionName = row.session_name || "";
				const entry = document.createElement("li");
				entry.append(textNode("strong", `${person} · ${Number(row.quantity || 1)} suất`),
					textNode("span", [meal, sessionName].filter(Boolean).join(" · ")));
				if (row.reason) entry.appendChild(textNode("span", `Lý do: ${row.reason}`));
				if (row.created_at) entry.appendChild(textNode("span", `Đăng ký: ${displayDateTime(row.created_at)}`));
				selected.appendChild(entry);
			});
			wrap.append(heading, selected);
		}
		return wrap;
	}

	async function openUndoConfirmation(history, session, originalAudit, refresh) {
		history.overlay.hidden = true;
		const dialog = openDialog("Xác nhận hoàn tác", "is-medium");
		dialog.overlay.addEventListener("lunch-extension-dialog-closed", () => {
			history.overlay.hidden = false;
		}, { once: true });
		const cancel = managerButton("Quay lại", "lunch-extension-neutral");
		cancel.addEventListener("click", dialog.close);
		dialog.setFooter(cancel);
		const updateHistory = managerButton("Cập nhật lịch sử");
		updateHistory.addEventListener("click", () => {
			dialog.close();
			void refresh(false);
		});
		const showUnavailable = (root, error, fallback) => {
			const status = error?.status;
			const message = [401, 403].includes(status)
				? "Phiên đăng nhập hoặc quyền hoàn tác đã thay đổi."
				: [404, 409, 417, 422].includes(status)
					? "Thao tác này không còn đủ điều kiện hoàn tác."
					: fallback;
			setFormMessage(root, message);
			dialog.setFooter(cancel, updateHistory);
			updateHistory.focus();
		};
		const method = "food_order_app.lunch_extensions.undo";
		const identity = { session, original_audit: originalAudit };
		let preview;
		try {
			preview = await call(`${method}.preview_undo`, identity);
			if (!dialog.overlay.isConnected) return;
			if (!preview?.success) throw new Error("Undo unavailable");
		} catch (error) {
			if (dialog.overlay.isConnected) {
				showUnavailable(dialog.body, error, "Chưa tải được thông tin hoàn tác.");
			}
			return;
		}
		dialog.body.append(confirmationDetails([
			["Người dùng", preview.target_name || "—"],
			["Ngày ăn", displayMealDate(preview.meal_date)],
			["Phiên", preview.session_name || "—"],
			["Thao tác gốc", `${preview.source === "Admin Direct" ? "Trực tiếp" : requestStatusLabel(preview.original_status)} · ${requestTypeLabel(preview.request_type)}`],
			["Người xử lý ban đầu", preview.processor_name || "—"],
			["Xử lý lúc", displayDateTime(preview.processed_at)],
			["Số suất liên quan", preview.quantity],
			["Trạng thái sau hoàn tác", preview.status_after === "Pending" ? "Chờ duyệt" : "Đã hoàn tác"],
			["Bù trừ ví", preview.wallet_delta ? `${preview.wallet_delta > 0 ? "Hoàn" : "Trừ"} ${formatMoney(Math.abs(preview.wallet_delta))}` : "0 VNĐ"],
		]));
		const reason = document.createElement("textarea");
		reason.maxLength = 1000;
		reason.required = true;
		reason.placeholder = "Nhập lý do hoàn tác";
		const form = document.createElement("div");
		form.className = "lunch-extension-form";
		const reasonField = managerField("Lý do hoàn tác *", reason);
		form.append(reasonField);
		dialog.body.append(form);
		const confirm = managerButton("Xác nhận hoàn tác", "lunch-extension-danger");
		dialog.setFooter(cancel, confirm);
		let attempt = null;
		reason.addEventListener("input", () => clearInlineValidation(reasonField, reason));
		confirm.addEventListener("click", async () => {
			if (confirm.disabled) return;
			if (!attempt && !reason.value.trim()) {
				setInlineValidation(reasonField, reason, "Vui lòng nhập lý do hoàn tác.");
				focusFirstInvalid([reason]);
				return;
			}
			attempt ||= { ...identity, version: preview.version, reason: reason.value.trim(), idempotency_key: requestKey("undo") };
			reason.disabled = true;
			cancel.disabled = true;
			setButtonLoading(confirm, true);
			try {
				const result = await call(`${method}.undo_adjustment`, attempt);
				if (!result?.success) throw new Error("Unconfirmed undo");
				dialog.close();
				void refresh();
			} catch (error) {
				setButtonLoading(confirm, false);
				cancel.disabled = false;
				if ([400, 401, 403, 404, 409, 417, 422].includes(error?.status)) {
					showUnavailable(form, error, "Không thể hoàn tác thao tác này.");
				} else {
					confirm.textContent = "Gửi lại";
					confirm.disabled = false;
					setFormMessage(form, "Chưa nhận được xác nhận. Bấm Gửi lại để kiểm tra cùng thao tác.");
				}
			}
		});
	}

	async function openManagerHistory(session) {
		const dialog = openDialog("Lịch sử xử lý", "is-extra-wide");
		pinCloseButton(dialog);
		let requestPage = 1;
		let auditPage = 1;
		let requestPageSize = 10;
		let auditPageSize = 10;
		const render = async (section, completed = false) => {
			dialog.body.replaceChildren(textNode("p", "Đang tải lịch sử…", "lunch-extension-message"));
			try {
				const result = await call(`${extensionMethod}.admin_get_adjustment_history`, {
					session, request_page: requestPage, request_page_size: requestPageSize,
					audit_page: auditPage, audit_page_size: auditPageSize,
				});
				if (!result?.success) throw new Error("History unavailable");
				const history = Array.isArray(result.requests) ? result.requests : [];
				const audit = Array.isArray(result.audit) ? result.audit : [];
				dialog.body.replaceChildren();
				if (completed) {
					const notice = textNode("p", "Đã hoàn tác thao tác.", "lunch-extension-message");
					notice.setAttribute("role", "status");
					dialog.body.append(notice);
				}
				const requestSection = document.createElement("section");
				requestSection.className = "lunch-extension-history-section lunch-extension-history-decisions";
				requestSection.appendChild(textNode("h3", "Yêu cầu đã xử lý"));
				appendDetailTable(requestSection, [
					{ label: "STT", value: (_row, index) => (Number(result.request_pagination?.page || 1) - 1) * Number(result.request_pagination?.page_size || 10) + index + 1 },
					{ label: "Ngày ăn", value: (row) => displayMealDate(row.meal_date) || "—" },
					{ label: "Người dùng", value: (row) => row.full_name || row.real_name || "Không rõ" },
					{ label: "Phiên", value: (row) => row.session_name || "—" },
					{ label: "Loại", value: (row) => requestTypeLabel(row.request_type) },
					{ label: "Số suất", numeric: true, value: (row) => row.quantity || 0 },
					{ label: "Số tiền liên quan", value: historyFinancialSummary },
					{ label: "Gửi lúc", value: (row) => displayDateTime(row.requested_at) || "—" },
					{ label: "Người xử lý", value: (row) => row.processor_name || "—" },
					{ label: "Xử lý lúc", value: (row) => displayDateTime(row.processed_at) || "—" },
					{ label: "Kết quả", render: (row) => statusBadge(row.status) },
					{ label: "Phương thức", value: (row) => row.source === "Admin Direct" ? "Trực tiếp" : "Xử lý yêu cầu" },
					{ label: "Lý do", value: (row) => row.rejection_reason || row.reason || "—" },
					{ label: "Thao tác", render: (row) => {
						const action = row.undo_action;
						if (action?.state === "undone") return statusBadge("Undone", "Đã hoàn tác");
						if (action?.state === "blocked") return textNode("span", action.reason);
						if (action?.state !== "available") return textNode("span", "—");
						const button = managerButton("Hoàn tác", "lunch-extension-action lunch-extension-undo-action");
						button.addEventListener("click", () => void openUndoConfirmation(
							dialog, session, action.original_audit, async (success = true) => {
								await render("requests", success);
								if (success) {
									void refreshExtensionData();
									window.dispatchEvent(new Event("food-order-app:undo-completed"));
								}
							}
						));
						return button;
					} },
				], history);
				requestSection.appendChild(createServerPager(
					result.request_pagination,
					requestPageSize,
					(nextPage) => { requestPage = nextPage; void render("requests"); },
					(nextSize) => { requestPageSize = nextSize; requestPage = 1; void render("requests"); },
					"yêu cầu đã xử lý",
				));
				const auditSection = document.createElement("section");
				auditSection.className = "lunch-extension-history-section";
				auditSection.appendChild(textNode("h3", "Nhật ký xử lý"));
				appendDetailTable(auditSection, [
					{ label: "STT", value: (_row, index) => (Number(result.audit_pagination?.page || 1) - 1) * Number(result.audit_pagination?.page_size || 10) + index + 1 },
					{ label: "Thời điểm", value: (row) => displayDateTime(row.occurred_at) || "—" },
					{ label: "Người dùng liên quan", value: (row) => row.full_name || row.real_name || "—" },
					{ label: "Hành động", value: (row) => auditActionLabel(row.action) },
					{ label: "Người thực hiện", value: (row) => row.actor_name || "—" },
					{ label: "Kết quả", render: (row) => statusBadge(row.outcome === "Succeeded" ? "Approved" : row.outcome, auditOutcomeLabel(row.outcome)) },
					{ label: "Ghi chú", value: (row) => row.reason || row.summary || "—" },
				], audit);
				auditSection.appendChild(createServerPager(
					result.audit_pagination,
					auditPageSize,
					(nextPage) => { auditPage = nextPage; void render("audit"); },
					(nextSize) => { auditPageSize = nextSize; auditPage = 1; void render("audit"); },
					"nhật ký xử lý",
				));
				dialog.body.append(requestSection, auditSection);
				if (section) revealDialogRows(section === "audit" ? auditSection : requestSection);
			} catch (error) {
				dialog.body.replaceChildren(textNode("p", "Không tải được lịch sử xử lý. Quyền quản trị hoặc dữ liệu có thể đã thay đổi.", "lunch-extension-form-message"));
			}
		};
		await render();
	}

	function openExtensionConfirmation(title, content, onConfirm, confirmLabel = "Xác nhận", confirmClass = "lunch-extension-action") {
		const previous = Array.from(document.querySelectorAll(".lunch-extension-modal")).at(-1);
		if (previous) previous.hidden = true;
		const dialog = openDialog(title, "is-medium");
		const restorePrevious = () => {
			if (previous && previous.isConnected) previous.hidden = false;
		};
		dialog.overlay.addEventListener("lunch-extension-dialog-closed", restorePrevious, { once: true });
		const messageNode = content instanceof Node ? content : textNode("p", content, "lunch-extension-message");
		const cancel = managerButton("Quay lại", "lunch-extension-neutral");
		const confirm = managerButton(confirmLabel, confirmClass);
		cancel.addEventListener("click", dialog.close);
		confirm.addEventListener("click", async () => {
			setButtonLoading(confirm, true, "Đang xử lý…");
			cancel.disabled = true;
			try {
				await onConfirm();
				dialog.close();
			} catch (error) {
				setFormMessage(dialog.body, "Chưa nhận được xác nhận xử lý. Vui lòng kiểm tra lịch sử và số dư trước khi thử lại.");
				setButtonLoading(confirm, false);
				confirm.disabled = false;
				cancel.disabled = false;
			}
		});
		dialog.body.append(messageNode);
		dialog.setFooter(cancel, confirm);
	}

	function openRejectionDialog(title, content, count, servings, onConfirm) {
		const previous = Array.from(document.querySelectorAll(".lunch-extension-modal")).at(-1);
		if (previous) previous.hidden = true;
		const dialog = openDialog(title, "is-medium");
		const restorePrevious = () => {
			if (previous && previous.isConnected) previous.hidden = false;
		};
		dialog.overlay.addEventListener("lunch-extension-dialog-closed", restorePrevious, { once: true });
		const form = document.createElement("div");
		form.className = "lunch-extension-form";
		form.append(content instanceof Node ? content : textNode("p", content || `Bạn đang từ chối ${count} yêu cầu · ${servings} suất ăn.`, "lunch-extension-message"));
		const reason = document.createElement("textarea");
		reason.placeholder = "Nhập lý do từ chối...";
		const submit = managerButton("Từ chối", "lunch-extension-danger");
		const cancel = managerButton("Quay lại", "lunch-extension-neutral");
		cancel.addEventListener("click", dialog.close);
		const reasonField = managerField("Lý do từ chối *", reason);
		reason.addEventListener("input", () => clearInlineValidation(reasonField, reason));
		submit.addEventListener("click", async () => {
			if (!reason.value.trim()) {
				setInlineValidation(reasonField, reason, "Vui lòng nhập lý do từ chối.");
				focusFirstInvalid([reason]);
				return;
			}
			clearInlineValidation(reasonField, reason);
			setButtonLoading(submit, true, "Đang từ chối…");
			cancel.disabled = true;
			try {
				await onConfirm(reason.value.trim());
				dialog.close();
			} catch (error) {
				setFormMessage(form, "Không thể từ chối yêu cầu. Vui lòng kiểm tra lại trạng thái mới nhất.");
				cancel.disabled = false;
				setButtonLoading(submit, false);
				submit.disabled = false;
			}
		});
		form.append(reasonField);
		dialog.body.appendChild(form);
		dialog.setFooter(cancel, submit);
	}

	function makeManagerSearch(session, onSelected) {
		const wrap = document.createElement("div");
		wrap.className = "lunch-extension-user-search";
		const input = document.createElement("input");
		input.type = "search";
		input.placeholder = "Tìm tên hoặc phòng ban";
		input.autocomplete = "off";
		input.dataset.testid = "manager-user-search";
		const results = document.createElement("div");
		results.className = "lunch-extension-user-search-results";
		results.setAttribute("aria-label", "Kết quả tìm người dùng");
		const pagerHost = document.createElement("div");
		pagerHost.className = "lunch-extension-picker-pager";
		let searchTimer = null;
		let sequence = 0;
		let page = 1;
		let pageSize = 20;
		const render = (rows, pagination) => {
			results.replaceChildren();
			if (!rows.length) {
				results.appendChild(textNode("p", "Không tìm thấy người dùng phù hợp.", "lunch-extension-message"));
			} else {
				rows.forEach((row) => {
					const option = document.createElement("button");
					option.type = "button";
					option.className = "lunch-extension-user-search-result";
					option.dataset.testid = "manager-user-result";
					option.disabled = !Number(row.is_active);
					const name = row.full_name || row.real_name || "Không rõ";
					const secondary = [
						row.real_name && row.real_name !== name ? row.real_name : "",
						row.department || "Chưa cập nhật đơn vị",
						`Ví ${formatMoney(row.wallet_balance)}`,
					].filter(Boolean).join(" · ");
					option.append(textNode("strong", name), textNode("span", secondary));
					option.addEventListener("click", () => {
						++sequence;
						if (searchTimer) window.clearTimeout(searchTimer);
						onSelected(row);
						wrap.hidden = true;
					});
					results.appendChild(option);
				});
			}
			pagerHost.replaceChildren(createServerPager(
				pagination,
				pageSize,
				(nextPage) => { page = nextPage; void search(true); },
				(nextSize) => { pageSize = nextSize; page = 1; void search(true); },
				"danh sách người dùng",
			));
		};
		const search = async (reveal = false) => {
			const current = ++sequence;
			const term = input.value.trim();
			results.replaceChildren(textNode("p", "Đang tìm người dùng…", "lunch-extension-message"));
			try {
				const payload = await call("food_order_app.lunch_extensions.admin.admin_search_users", { search_text: term, page, page_size: pageSize });
				if (current === sequence) {
					render(Array.isArray(payload) ? payload : (payload?.data || []), payload?.pagination || {});
					if (reveal) revealDialogRows(results);
				}
			} catch (error) {
				if (current === sequence) {
					results.replaceChildren(textNode("p", "Không thể tìm người dùng. Vui lòng thử lại.", "lunch-extension-form-message"));
					pagerHost.replaceChildren();
				}
			}
		};
		input.addEventListener("input", () => {
			if (searchTimer) window.clearTimeout(searchTimer);
			++sequence; // invalidate in-flight results as soon as the query changes
			results.replaceChildren(textNode("p", "Đang tìm người dùng…", "lunch-extension-message"));
			pagerHost.replaceChildren();
			searchTimer = window.setTimeout(() => { page = 1; void search(); }, 240);
		});
		wrap.append(input, results, pagerHost);
		wrap.reopen = () => {
			wrap.hidden = false;
			void search();
			input.focus();
		};
		void search();
		return wrap;
	}

	async function openManagerSupplementDialog(session, refresh) {
		const dialog = openDialog("Bổ sung suất ăn trực tiếp", "is-medium");
		const form = document.createElement("div");
		form.className = "lunch-extension-form";
		form.dataset.testid = "manager-supplement";
		dialog.body.appendChild(textNode("p", "Đang tải thông tin phiên…", "lunch-extension-message"));
		let selectedUser = null;
		let menuRows = [];
		let sessionContext = null;
		const selected = textNode("p", "", "lunch-extension-message");
		const clearSelection = managerButton("Đổi người dùng", "lunch-extension-outline");
		clearSelection.hidden = true;
		clearSelection.classList.add("lunch-extension-selection-clear");
		const selectedRow = document.createElement("div");
		selectedRow.className = "lunch-extension-selected-user";
		selectedRow.append(selected, clearSelection);
		selectedRow.hidden = true;
		const sessionInfo = textNode("p", "Đang tải thông tin buổi ăn…", "lunch-extension-session-info");
		const estimate = textNode("div", "", "lunch-extension-estimate is-grid");
		const menu = document.createElement("select");
		menu.dataset.testid = "manager-menu";
		const quantity = document.createElement("input");
		quantity.type = "number";
		quantity.min = "1";
		quantity.max = "50";
		quantity.value = "1";
		const reason = document.createElement("textarea");
		reason.placeholder = "Ghi chú bổ sung (nếu có)";
		const submit = managerButton("Tiếp tục");
		const menuField = managerField("Món ăn (trong phiên) *", menu);
		const quantityField = managerField("Số suất bổ sung (1–50) *", quantity);
		const reasonField = managerField("Ghi chú", reason);
		try {
			const [context, menus] = await Promise.all([
				call("food_order_app.lunch_extensions.admin.admin_get_session_context", { session }),
				call("food_order_app.lunch_extensions.admin.admin_get_session_menu_items", { session }),
			]);
			sessionContext = context || null;
			sessionInfo.textContent = `Phiên: ${context?.session_name || "Buổi ăn"} · Ngày ăn ${displayMealDate(context?.meal_date) || "—"} · Trạng thái ${sessionStatusLabel(context?.status)}`;
			menuRows = menus || [];
			(menuRows || []).forEach((item) => {
				const option = document.createElement("option");
				option.value = item.name;
				option.textContent = `${item.item_name} · ${formatMoney(item.price)}`;
				menu.appendChild(option);
			});
			if (menuRows.length === 1) menuField.hidden = true;
		} catch (error) {
			setFormMessage(form, "Không tải được thực đơn của buổi ăn.");
		}
		const updateEstimate = () => {
			const item = menuRows.find((row) => row.name === menu.value);
			const count = Number(quantity.value || 0);
			estimate.replaceChildren();
			estimate.append(textNode("span", "Đơn giá"), textNode("strong", item ? formatMoney(item.price) : "—"),
				textNode("span", "Dự kiến trừ ví"), textNode("strong", item && Number.isInteger(count) && count >= 1 && count <= 50 ? formatMoney(Number(item.price) * count) : "—"));
		};
		menu.addEventListener("change", () => { clearInlineValidation(menuField, menu); updateEstimate(); });
		quantity.addEventListener("input", () => { clearInlineValidation(quantityField, quantity); updateEstimate(); });
		updateEstimate();
		const search = makeManagerSearch(session, (user) => {
			selectedUser = user;
			selected.textContent = [user.full_name || user.real_name || "Không rõ", user.full_name && user.real_name !== user.full_name ? user.real_name : "", user.department, `Ví ${formatMoney(user.wallet_balance)}`].filter(Boolean).join(" · ");
			selectedRow.hidden = false;
			searchField.hidden = true;
			clearSelection.hidden = false;
			clearInlineValidation(searchField, search.querySelector("input"));
		});
		const searchField = document.createElement("div");
		searchField.className = "lunch-extension-manager-field";
		const searchCaption = document.createElement("label");
		const searchInput = search.querySelector("input");
		searchInput.id = requestKey("manager-user-search");
		searchInput.setAttribute("aria-required", "true");
		searchCaption.htmlFor = searchInput.id;
		searchCaption.append(fieldCaption("Chọn người dùng", true));
		searchField.append(searchCaption, search);
		clearSelection.addEventListener("click", () => {
			selectedUser = null;
			selected.textContent = "";
			selectedRow.hidden = true;
			searchField.hidden = false;
			search.reopen();
		});
		submit.addEventListener("click", () => {
			const item = menuRows.find((row) => row.name === menu.value);
			const count = Number(quantity.value);
			const invalid = [];
			if (!selectedUser) {
				setInlineValidation(searchField, search.querySelector("input"), "Vui lòng chọn người dùng cần bổ sung.");
				invalid.push(search);
			} else clearInlineValidation(searchField, search.querySelector("input"));
			if (!item) {
				setInlineValidation(menuField, menu, "Vui lòng chọn món ăn hợp lệ.");
				invalid.push(menu);
			} else clearInlineValidation(menuField, menu);
			if (!Number.isInteger(count) || count < 1 || count > 50) {
				setInlineValidation(quantityField, quantity, !quantity.value.trim() && !quantity.validity.badInput ? "Vui lòng nhập số suất bổ sung." : "Số suất bổ sung phải là số nguyên từ 1 đến 50.");
				invalid.push(quantity);
			} else clearInlineValidation(quantityField, quantity);
			if (invalid.length) {
				focusFirstInvalid(invalid);
				return;
			}
			const args = {
				session, zalo_user: selectedUser.name, menu_item: item.name, quantity: count,
				reason: reason.value.trim(), idempotency_key: requestKey("manager-supplement"),
			};
			openExtensionConfirmation("Xác nhận bổ sung suất ăn", confirmationDetails([
				["Người được bổ sung", selectedUser.full_name || selectedUser.real_name || "Người dùng đã chọn"],
				["Ngày ăn", displayMealDate(sessionContext?.meal_date) || "Theo buổi ăn đang chọn"],
				["Phiên", sessionContext?.session_name || "Phiên đang chọn"],
				["Trạng thái buổi ăn", sessionStatusLabel(sessionContext?.status)],
				menuRows.length > 1 ? ["Món ăn", item.item_name || "Suất ăn"] : null,
				["Số suất bổ sung", `${count} suất`],
				["Đơn giá", formatMoney(item.price)],
				["Tổng tiền dự kiến trừ ví", formatMoney(Number(item.price) * count)],
				["Ghi chú", reason.value.trim() || "Không có"],
			]), async () => {
				const result = await call(`${extensionMethod}.admin_direct_supplement`, args);
				if (!result || !result.success) throw new Error("Direct supplement failed");
				dialog.close();
				await refresh().catch(() => {});
				refreshLegacyPresentationAfterFinancialMutation();
			});
		});
		form.append(sessionInfo, searchField, selectedRow, menuField, quantityField, reasonField);
		dialog.body.replaceChildren(form);
		dialog.setFooter(estimate, submit);
	}

	async function openManagerCancellationDialog(session, refresh) {
		const dialog = openDialog("Hủy đăng ký trực tiếp", "is-wide");
		const form = document.createElement("div");
		form.className = "lunch-extension-form";
		form.dataset.testid = "manager-cancellation";
		let selectedUser = null;
		let currentRows = [];
		let sessionContext = null;
		let searchTimer = null;
		let searchSequence = 0;
		let ordersPage = 1;
		let ordersPageSize = 20;
		const sessionInfo = textNode("p", "Đang tải thông tin buổi ăn…", "lunch-extension-session-info");
		const search = document.createElement("input");
		search.type = "search";
		search.placeholder = "Tìm tên, phòng ban hoặc món ăn";
		search.autocomplete = "off";
		search.dataset.testid = "manager-order-search";
		const orders = document.createElement("div");
		orders.className = "lunch-extension-orders";
		const ordersPager = document.createElement("div");
		ordersPager.className = "lunch-extension-picker-pager";
		const selected = textNode("div", "", "lunch-extension-estimate is-grid");
		const reason = document.createElement("textarea");
		reason.placeholder = "Nhập lý do hủy...";
		const submit = managerButton("Tiếp tục", "lunch-extension-danger");
		const reasonField = managerField("Lý do hủy *", reason);
		const selectedRows = () => Array.from(orders.querySelectorAll("input[type='checkbox']:checked"))
			.map((node) => currentRows.find((row) => row.name === node.value)).filter(Boolean);
		const syncSelection = () => {
			const rows = selectedRows();
			selectedUser = rows[0]?.zalo_user || null;
			// Pay is persisted as a signed negative Transaction amount by the
			// legacy accounting model. This is presentation-only: a refund preview
			// communicates the positive amount returning to the user's wallet.
			const refund = rows.reduce((total, row) => total + Math.abs(Number(row.pay_amount || 0)), 0);
			selected.replaceChildren(textNode("span", "Số suất cần hủy"), textNode("strong", rows.length),
				textNode("span", "Dự kiến hoàn ví"), textNode("strong", formatMoney(refund)));
			orders.querySelectorAll("input[type='checkbox']").forEach((checkbox) => {
				const row = currentRows.find((item) => item.name === checkbox.value);
				checkbox.disabled = Boolean(selectedUser && !checkbox.checked && row?.zalo_user !== selectedUser);
			});
		};
		const renderOrders = (rows) => {
			currentRows = rows || [];
			orders.replaceChildren();
			if (!currentRows.length) {
				orders.appendChild(textNode("p", "Không có suất ăn còn hiệu lực phù hợp trong buổi này.", "lunch-extension-message"));
				selectedUser = null;
				syncSelection();
				return;
			}
			const showDish = hasDistinctDishNames(currentRows);
			currentRows.forEach((row, index) => {
				const label = document.createElement("label");
				label.className = "lunch-extension-order-choice";
				const checkbox = document.createElement("input");
				checkbox.type = "checkbox";
				checkbox.value = row.name;
				checkbox.dataset.testid = "manager-order";
				const details = document.createElement("span");
				details.className = "lunch-extension-order-choice-details";
				const name = row.full_name || row.real_name || "Người dùng";
				details.appendChild(textNode("strong", `${name} · Suất ${(ordersPage - 1) * ordersPageSize + index + 1}`));
				if (showDish && row.item_name) details.appendChild(textNode("span", row.item_name));
				const meta = [
					row.department || "",
					row.session_name || "",
					row.meal_date ? `Ngày ăn ${displayMealDate(row.meal_date)}` : "",
					row.created_at ? `Đăng ký ${displayDateTime(row.created_at)}` : "",
				].filter(Boolean).join(" · ");
				details.append(textNode("span", meta), textNode("strong", `Đã trừ ${formatMoney(Math.abs(Number(row.pay_amount || 0)))}`, "lunch-extension-order-amount"));
				checkbox.addEventListener("change", () => {
					clearInlineValidation(orders, null);
					syncSelection();
				});
				label.append(checkbox, details);
				orders.appendChild(label);
			});
			syncSelection();
		};
		const loadOrders = async (requestedPage = ordersPage, reveal = false) => {
			ordersPage = requestedPage;
			const sequence = ++searchSequence;
			orders.replaceChildren(textNode("p", "Đang tải suất ăn hợp lệ…", "lunch-extension-message"));
			ordersPager.replaceChildren();
			syncSelection();
			try {
				const result = await call("food_order_app.lunch_extensions.admin.admin_list_active_orders", { session, search_text: search.value.trim(), page: ordersPage, page_size: ordersPageSize });
				if (sequence === searchSequence) {
					renderOrders(result?.data || []);
					ordersPager.replaceChildren(createServerPager(
						result?.pagination || {},
						ordersPageSize,
						(nextPage) => { void loadOrders(nextPage, true); },
						(nextSize) => { ordersPageSize = nextSize; void loadOrders(1, true); },
						"suất ăn hợp lệ",
					));
					if (reveal) revealDialogRows(orders);
				}
			} catch (error) {
				if (sequence === searchSequence) {
					orders.replaceChildren(textNode("p", "Không thể tải suất ăn hợp lệ.", "lunch-extension-form-message"));
					ordersPager.replaceChildren();
				}
			}
		};
		search.addEventListener("input", () => {
			if (searchTimer) window.clearTimeout(searchTimer);
			++searchSequence;
			orders.replaceChildren(textNode("p", "Đang tải suất ăn hợp lệ…", "lunch-extension-message"));
			ordersPager.replaceChildren();
			syncSelection();
			searchTimer = window.setTimeout(() => { void loadOrders(1); }, 240);
		});
		reason.addEventListener("input", () => clearInlineValidation(reasonField, reason));
		submit.addEventListener("click", () => {
			const rows = selectedRows();
			const selectedOrders = rows.map((row) => row.name);
			const invalid = [];
			if (!selectedUser || !selectedOrders.length) {
				setInlineValidation(orders, null, "Vui lòng chọn ít nhất một suất ăn cần hủy.");
				invalid.push(orders);
			} else clearInlineValidation(orders, null);
			if (!reason.value.trim()) {
				setInlineValidation(reasonField, reason, "Vui lòng nhập lý do hủy.");
				invalid.push(reason);
			} else clearInlineValidation(reasonField, reason);
			if (invalid.length) {
				focusFirstInvalid(invalid);
				return;
			}
			const refund = rows.reduce((total, row) => total + Math.abs(Number(row.pay_amount || 0)), 0);
			const first = rows[0] || {};
			const args = {
				session, zalo_user: selectedUser, lunch_orders: selectedOrders,
				reason: reason.value.trim(), idempotency_key: requestKey("manager-cancel"),
			};
			openExtensionConfirmation("Xác nhận hủy đăng ký", confirmationDetails([
				["Người bị hủy đăng ký", first.full_name || first.real_name || "Người dùng đã chọn"],
				["Ngày ăn", displayMealDate(first.meal_date || sessionContext?.meal_date) || "Theo buổi ăn đang chọn"],
				["Phiên", first.session_name || sessionContext?.session_name || "Phiên đang chọn"],
				["Trạng thái buổi ăn", sessionStatusLabel(sessionContext?.status)],
				["Số suất sẽ hủy", `${selectedOrders.length} suất`],
				["Tổng tiền dự kiến hoàn vào ví", formatMoney(refund)],
				["Lý do hủy", reason.value.trim()],
			], rows), async () => {
				const result = await call(`${extensionMethod}.admin_direct_cancel`, args);
				if (!result || !result.success) throw new Error("Direct cancellation failed");
				dialog.close();
				await refresh().catch(() => {});
				refreshLegacyPresentationAfterFinancialMutation();
			}, "Xác nhận hủy", "lunch-extension-danger");
		});
		form.append(sessionInfo, managerField("Tìm suất ăn", search), fieldCaption("Chọn suất cần hủy", true), textNode("p", "Mỗi lần chỉ hủy suất của một người.", "lunch-extension-message"), orders, ordersPager, reasonField);
		dialog.body.appendChild(form);
		dialog.setFooter(selected, submit);
		try {
			const context = await call("food_order_app.lunch_extensions.admin.admin_get_session_context", { session });
			sessionContext = context || null;
			sessionInfo.textContent = `Phiên: ${context?.session_name || "Buổi ăn"} · Ngày ăn ${displayMealDate(context?.meal_date) || "—"} · Trạng thái ${sessionStatusLabel(context?.status)}`;
		} catch (error) {
			sessionInfo.textContent = "Thông tin buổi ăn đang được xác minh.";
		}
		void loadOrders();
	}

	async function openManagerPendingDialog(session, refresh, type) {
		const isSupplement = type === "Supplement";
		const dialog = openDialog(isSupplement ? "Yêu cầu bổ sung chờ duyệt" : "Yêu cầu hủy chờ duyệt", "is-extra-wide");
		let page = 1;
		let pageSize = 20;
		let currentRows = [];
		const selectedNames = new Set();
		const rowForName = (name) => currentRows.find((row) => row.name === name);
		const showOutcome = (decision, succeeded, total) => {
			if (succeeded === total) return false;
			const outcome = openDialog("Kết quả xử lý yêu cầu", "is-medium");
			pinCloseButton(outcome);
			outcome.body.append(textNode("p", `Đã ${decision === "approve" ? "duyệt" : "từ chối"} ${succeeded}/${total} yêu cầu. Các yêu cầu còn lại đã thay đổi trạng thái hoặc bị máy chủ từ chối; danh sách đã được làm mới.`, "lunch-extension-message"));
			return true;
		};
		const render = async (requestedPage = page) => {
			page = requestedPage;
			pinCloseButton(dialog);
			dialog.body.scrollTop = 0;
			dialog.body.replaceChildren(textNode("p", "Đang tải yêu cầu chờ xử lý…", "lunch-extension-message"));
			try {
				const payload = await call(`${extensionMethod}.admin_list_pending_adjustment_requests`, { session, request_type: type, page, page_size: pageSize });
				currentRows = payload?.data || [];
				const pager = payload?.pagination || {};
				selectedNames.clear(); // selection is intentionally limited to the displayed backend page.
				dialog.body.replaceChildren();
				if (!currentRows.length) {
					dialog.body.append(textNode("p", "Không còn yêu cầu chờ xử lý trong nhóm này.", "lunch-extension-message"));
					return;
				}
				const selectionArea = document.createElement("div");
				selectionArea.className = "lunch-extension-pending-selection-area";
				const selectionSummary = textNode("p", "Đã chọn: 0 yêu cầu · 0 suất ăn", "lunch-extension-pending-selection-summary");
				const tableWrap = document.createElement("div");
				tableWrap.className = "lunch-extension-detail-table-wrap lunch-extension-pending-table-wrap";
				const table = document.createElement("table");
				table.className = "lunch-extension-detail-table lunch-extension-pending-table";
				const head = document.createElement("thead");
				const headRow = document.createElement("tr");
				const selectAll = document.createElement("input");
				selectAll.type = "checkbox";
				selectAll.setAttribute("aria-label", "Chọn tất cả yêu cầu trên trang này");
				const selectHead = document.createElement("th");
				selectHead.dataset.label = "Chọn";
				selectHead.textContent = "Chọn";
				const selectAllLabel = document.createElement("label");
				selectAllLabel.className = "lunch-extension-pending-select-all";
				selectAllLabel.append(selectAll, textNode("span", "Chọn tất cả trên trang này"));
				selectionArea.prepend(selectAllLabel);
				headRow.append(selectHead, ...["STT", "Người yêu cầu", "Ngày ăn", "Phiên", "Số suất", "Gửi lúc", "Lý do", "Trạng thái"].map((label) => {
					const cell = textNode("th", label);
					cell.dataset.label = label;
					return cell;
				}));
				head.appendChild(headRow);
				const body = document.createElement("tbody");
				const checkboxes = [];
				const checkedRows = () => Array.from(selectedNames).map(rowForName).filter(Boolean);
				const syncSelection = () => {
					const items = checkedRows();
					const count = items.length;
					const servings = items.reduce((total, row) => total + (Number(row.quantity) || 0), 0);
					selectionSummary.textContent = `Đã chọn: ${count} yêu cầu · ${servings} suất ăn`;
					if (count) clearInlineValidation(selectionArea, null);
					selectAll.checked = count === currentRows.length;
					selectAll.indeterminate = count > 0 && count < currentRows.length;
				};
				currentRows.forEach((row, index) => {
					const tr = document.createElement("tr");
					const checkbox = document.createElement("input");
					checkbox.type = "checkbox";
					checkbox.value = row.name;
					checkbox.dataset.testid = "pending-request-select";
					checkbox.setAttribute("aria-label", `Chọn yêu cầu của ${row.full_name || row.real_name || "người dùng"}`);
					checkbox.addEventListener("change", () => {
						if (checkbox.checked) selectedNames.add(row.name); else selectedNames.delete(row.name);
						syncSelection();
					});
					checkboxes.push(checkbox);
					const selectCell = document.createElement("td");
					selectCell.dataset.label = "Chọn";
					const selectLabel = document.createElement("label");
					selectLabel.className = "lunch-extension-pending-select";
					selectLabel.appendChild(checkbox);
					selectCell.appendChild(selectLabel);
					const detailCells = [
						["STT", (Number(pager.page || 1) - 1) * Number(pager.page_size || pageSize) + index + 1],
						["Người yêu cầu", row.full_name || row.real_name || "Không rõ"],
						["Ngày ăn", displayMealDate(row.meal_date) || "—"],
						["Phiên", row.session_name || "—"],
						["Số suất", row.quantity || 0, "is-number"],
						["Gửi lúc", displayDateTime(row.requested_at) || "—"],
						["Lý do", row.reason || "—"],
						["Trạng thái", "Chờ duyệt"],
					].map(([label, value, className]) => {
						const cell = textNode("td", "", className || "");
						cell.dataset.label = label;
						setDetailCellText(cell, value);
						if (label === "Trạng thái") cell.replaceChildren(statusBadge("Pending"));
						if (!cell.textContent.trim() || cell.textContent === "—") cell.dataset.empty = "true";
						return cell;
					});
					tr.append(selectCell, ...detailCells);
					body.appendChild(tr);
				});
				table.append(head, body);
				tableWrap.appendChild(table);
				const approve = managerButton("Duyệt", "lunch-extension-action");
				approve.dataset.testid = "pending-approve";
				const reject = managerButton("Từ chối", "lunch-extension-danger");
				reject.dataset.testid = "pending-reject";
				const close = managerButton("Đóng", "lunch-extension-neutral");
				const process = async (decision, reason) => {
					const items = checkedRows();
					if (!items.length) return;
					[approve, reject, close, selectAll, ...checkboxes].forEach((control) => { control.disabled = true; });
					const results = [];
					for (const item of items) {
						try {
							const result = await call(`${extensionMethod}.admin_decide_adjustment_request`, {
								request: item.name, decision, rejection_reason: reason || undefined,
								decision_version: item.decision_version || undefined,
							});
							results.push(Boolean(result?.success && !result.replayed));
						} catch (error) { results.push(false); }
					}
					await refresh().catch(() => {});
					dialog.close();
					const succeeded = results.filter(Boolean).length;
					const partial = showOutcome(decision, succeeded, items.length);
					if (decision === "approve" && succeeded && !partial) refreshLegacyPresentationAfterFinancialMutation();
				};
				approve.addEventListener("click", () => {
					const items = checkedRows();
					if (!items.length) {
						setInlineValidation(selectionArea, null, "Vui lòng chọn ít nhất một yêu cầu để duyệt.");
						focusFirstInvalid([selectAll]);
						return;
					}
					const servings = items.reduce((total, row) => total + (Number(row.quantity) || 0), 0);
					openExtensionConfirmation(
						isSupplement ? "Xác nhận duyệt yêu cầu bổ sung" : "Xác nhận duyệt yêu cầu hủy sau hạn",
						confirmationDetails([
							["Loại nghiệp vụ", isSupplement ? "Duyệt yêu cầu bổ sung" : "Duyệt yêu cầu hủy sau hạn"],
							["Tổng cộng", `${items.length} yêu cầu · ${servings} suất ăn`],
						], items),
						async () => process("approve"),
						"Duyệt yêu cầu"
					);
				});
				reject.addEventListener("click", () => {
					const items = checkedRows();
					if (!items.length) {
						setInlineValidation(selectionArea, null, "Vui lòng chọn ít nhất một yêu cầu để từ chối.");
						focusFirstInvalid([selectAll]);
						return;
					}
					const servings = items.reduce((total, row) => total + (Number(row.quantity) || 0), 0);
					openRejectionDialog(
						isSupplement ? "Từ chối yêu cầu bổ sung" : "Từ chối yêu cầu hủy sau hạn",
						confirmationDetails([
							["Loại nghiệp vụ", isSupplement ? "Từ chối yêu cầu bổ sung" : "Từ chối yêu cầu hủy sau hạn"],
							["Tổng cộng", `${items.length} yêu cầu · ${servings} suất ăn`],
						], items),
						items.length,
						servings,
						async (reason) => process("reject", reason)
					);
				});
				close.addEventListener("click", dialog.close);
				selectAll.addEventListener("change", () => {
					checkboxes.forEach((checkbox) => { checkbox.checked = selectAll.checked; if (checkbox.checked) selectedNames.add(checkbox.value); else selectedNames.delete(checkbox.value); });
					syncSelection();
				});
				dialog.body.append(
					selectionArea,
					tableWrap,
					createServerPager(pager, pageSize, (nextPage) => { void render(nextPage); }, (nextSize) => { pageSize = nextSize; void render(1); }, isSupplement ? "yêu cầu bổ sung chờ duyệt" : "yêu cầu hủy chờ duyệt"),
				);
				dialog.setFooter(selectionSummary, approve, reject, close);
				syncSelection();
			} catch (error) {
				dialog.body.replaceChildren(textNode("p", "Không thể tải danh sách yêu cầu chờ. Vui lòng thử lại.", "lunch-extension-form-message"));
			}
		};
		await render();
	}

	async function renderManagerActionsV2(root, session, refresh) {
		const section = document.createElement("section");
		section.className = "lunch-extension-manager";
		section.dataset.testid = "manager-actions";
		section.appendChild(textNode("strong", "Quản trị bếp", "lunch-extension-manager-title"));
		const toolbar = document.createElement("div");
		toolbar.className = "lunch-extension-manager-toolbar";
		const supplement = managerButton("Bổ sung trực tiếp");
		const cancellation = managerButton("Hủy trực tiếp", "lunch-extension-danger");
		const history = managerButton("Lịch sử xử lý", "lunch-extension-teal");
		const conferenceRole = document.getElementById("lunch-extension-root")?.dataset.conferenceRole;
		for (const [label, href] of (conferenceRole === "Admin" ? [
			["Quản lý cơm hội nghị", "/com-hoi-nghi"], ["Tổng hợp phục vụ", "/com-hoi-nghi?view=service"],
		] : conferenceRole === "Quản trị bếp" ? [["Tổng hợp phục vụ", "/com-hoi-nghi?view=service"]] : [])) {
			const link = textNode("a", label, "lunch-extension-outline");
			link.href = href;
			toolbar.appendChild(link);
		}
		// These mutation controls are not placeholders.  The extension shows each
		// one only after the server confirms that its own business rule permits it.
		supplement.hidden = true;
		cancellation.hidden = true;
		history.dataset.testid = "manager-history";
		supplement.addEventListener("click", () => { void openManagerSupplementDialog(session, refresh); });
		cancellation.addEventListener("click", () => { void openManagerCancellationDialog(session, refresh); });
		history.addEventListener("click", () => { void openManagerHistory(session); });
		toolbar.append(supplement, cancellation, history);
		const pendingSummary = document.createElement("div");
		pendingSummary.className = "lunch-extension-manager-pending-summary";
		section.append(toolbar, pendingSummary);
		const refreshPending = async () => {
			try {
				const payload = await call(`${extensionMethod}.admin_list_pending_adjustment_requests`, { session, page: 1, page_size: 10 });
				const summary = payload?.summary || {};
				pendingSummary.replaceChildren();
				["Supplement", "Cancellation"].forEach((type) => {
					const group = summary[type] || { request_count: 0, serving_count: 0 };
					if (!Number(group.request_count || 0)) return;
					const row = document.createElement("div");
					row.className = "lunch-extension-request-summary-row lunch-extension-manager-request-group";
					const copy = document.createElement("div");
					copy.className = "lunch-extension-request-summary-copy";
					const label = type === "Supplement" ? "Yêu cầu bổ sung" : "Yêu cầu hủy sau hạn";
					copy.append(
						textNode("strong", label),
						// The overview deliberately counts requests, not servings. Serving
						// totals remain in the detail dialog where the selected records are
						// visible and cannot be confused with the pending-request count.
						statusBadge("Pending", `${group.request_count} yêu cầu chờ duyệt`),
					);
					const button = managerButton(type === "Supplement" ? "Xem yêu cầu bổ sung" : "Xem yêu cầu hủy", "lunch-extension-outline");
					button.dataset.testid = type === "Supplement" ? "manager-pending-supplement" : "manager-pending-cancellation";
					button.addEventListener("click", () => { void openManagerPendingDialog(session, refresh, type); });
					row.append(copy, button);
					pendingSummary.appendChild(row);
				});
			} catch (error) {
				// Do not leave an empty/error panel in the frozen Vote layout.  A later
				// capability refresh will retry the authoritative server read.
				pendingSummary.replaceChildren();
			}
		};
		let disposed = false;
		const refreshEligibility = async () => {
			try {
				const context = await call("food_order_app.lunch_extensions.admin.admin_get_session_context", { session });
				if (disposed) return;
				const status = String(context?.status || "");
				supplement.hidden = !(status === "Open" || status === "Closed");
				// This boolean is calculated with the server clock and the same helper
				// that protects admin_direct_cancel; the client never decides expiry.
				cancellation.hidden = !Boolean(context?.is_closed_or_expired);
			} catch (error) {
				if (disposed) return;
				supplement.hidden = true;
				cancellation.hidden = true;
			}
		};
		const onVoteStatus = (event) => {
			if (event.detail?.session === session) void refreshEligibility();
		};
		window.addEventListener("food-order-app:vote-status", onVoteStatus);
		activeManagerRequestsController = {
			refresh: async () => { await Promise.all([refreshPending(), refreshEligibility()]); },
			dispose: () => {
				disposed = true;
				window.removeEventListener("food-order-app:vote-status", onVoteStatus);
			},
		};
		await activeManagerRequestsController.refresh();
		root.appendChild(section);
	}

	async function mount() {
		const root = document.getElementById("lunch-extension-root");
		const session = initialVoteParams.get("session");
		if (!root || !session || !window.frappe) return;
		// The server decides whether this isolated extension exists at all. A
		// URL, browser storage, or guest request cannot turn it on.
		const initialCapability = await call(`${extensionMethod}.get_extension_capability`, {}).catch(() => null);
		if (!initialCapability || !initialCapability.enabled) {
			root.replaceChildren();
			root.hidden = true;
			clearStatisticsDock();
			clearUserActions();
			clearUserRequestStatus();
			clearCapabilityController();
			clearManagerRequestsController();
			stopExtensionPoll();
			return;
		}

		const refresh = async () => {
			const capability = await call(`${extensionMethod}.get_extension_capability`, {}).catch(() => null);
			if (!capability || !capability.enabled) {
				root.replaceChildren();
				root.hidden = true;
				clearStatisticsDock();
				clearUserActions();
				clearUserRequestStatus();
				clearCapabilityController();
				clearManagerRequestsController();
				stopExtensionPoll();
				return false;
			}
			root.hidden = false;
			root.replaceChildren();
			clearStatisticsDock();
			clearUserActions();
			clearUserRequestStatus();
			clearCapabilityController();
			clearManagerRequestsController();
			const summaryResponse = await call(summaryMethod, { session }).catch(() => null);
			const summary = summaryResponse && summaryResponse.success ? summaryResponse.data : null;
			renderStatisticsDock(root, summary, capability, session);
			const workspace = document.createElement("section");
			workspace.className = "lunch-extension-workspace";
			workspace.dataset.testid = "extension-workspace";
			if (capability && capability.can_manage) {
				await renderManagerActionsV2(workspace, session, refresh);
			}
			renderUserActions(root, session, refresh, Boolean(capability && capability.can_request));
			// Request status is appended only after it has content. Keeping it out
			// of the Manager workspace prevents an empty framed gap between the
			// frozen legacy header and the legacy menu for an ordinary User.
			renderUserRequestStatusCompact(root, session, Boolean(capability && capability.can_request));
			if (workspace.childElementCount) root.appendChild(workspace);
			activeCapabilityController = {
				refresh: async () => {
					const next = await call(`${extensionMethod}.get_extension_capability`, {}).catch(() => null);
					if (!next || !next.enabled || Boolean(next.can_manage) !== Boolean(capability.can_manage) || Boolean(next.can_request) !== Boolean(capability.can_request)) {
						await refresh();
					}
				},
				dispose: () => {},
			};
			return true;
		};

		try {
			if (await refresh()) startExtensionPoll();
		} catch (error) {
			stopExtensionPoll();
			clearStatisticsDock();
			clearUserActions();
			clearUserRequestStatus();
			clearCapabilityController();
			clearManagerRequestsController();
			root.replaceChildren();
			const workspace = document.createElement("section");
			workspace.className = "lunch-extension-workspace";
			message(workspace, "Extension tạm thời không sẵn sàng. Chức năng đăng ký cũ không bị ảnh hưởng.");
			root.appendChild(workspace);
		}
	}

	if (window.frappe && frappe.ready) frappe.ready(mount);
	else document.addEventListener("DOMContentLoaded", mount);
})();
