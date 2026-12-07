/* Isolated extension UI. It never reads or sends the legacy zalo_id value. */
(function () {
	"use strict";

	const extensionMethod = "food_order_app.lunch_extensions.requests";
	const summaryMethod = "food_order_app.lunch_extensions.statistics.get_session_summary";

	function requestKey(prefix) {
		if (window.crypto && window.crypto.randomUUID) return `${prefix}-${window.crypto.randomUUID()}`;
		return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2)}-fallback`;
	}

	function call(method, args) {
		return frappe.call({ method, args }).then((response) => response.message);
	}

	function textNode(tag, value, className) {
		const node = document.createElement(tag);
		if (className) node.className = className;
		node.textContent = String(value || "");
		return node;
	}

	function message(root, value) {
		root.appendChild(textNode("p", value, "lunch-extension-message"));
	}

	async function loadMenu(session) {
		const payload = await call("food_order_app.api.get_menu", { session });
		if (!payload || !payload.success || !Array.isArray(payload.data)) throw new Error("Menu unavailable");
		return payload.data;
	}

	async function renderSupplement(root, session, refresh) {
		const form = document.createElement("div");
		form.className = "lunch-extension-form";
		form.dataset.testid = "user-supplement";
		form.appendChild(textNode("strong", "Yêu cầu bổ sung", ""));
		const select = document.createElement("select");
		select.dataset.testid = "user-supplement-menu";
		const quantity = document.createElement("input");
		quantity.type = "number";
		quantity.dataset.testid = "user-supplement-quantity";
		quantity.min = "1";
		quantity.max = "50";
		quantity.value = "1";
		const submit = textNode("button", "Gửi yêu cầu", "lunch-extension-action");
		submit.type = "button";
		form.appendChild(textNode("label", "Món ăn"));
		form.appendChild(select);
		form.appendChild(textNode("label", "Số suất (1–50)"));
		form.appendChild(quantity);
		form.appendChild(submit);
		root.appendChild(form);

		try {
			const menu = await loadMenu(session);
			menu.forEach((item) => {
				const option = document.createElement("option");
				option.value = item.name;
				option.textContent = `${item.item_name} (${item.price})`;
				select.appendChild(option);
			});
			if (!menu.length) throw new Error("No menu item");
		} catch (error) {
			submit.disabled = true;
			message(form, "Không tải được menu bổ sung. Chức năng đăng ký cũ không bị ảnh hưởng.");
			return;
		}

		submit.addEventListener("click", async () => {
			submit.disabled = true;
			try {
				const result = await call(`${extensionMethod}.submit_supplement_request`, {
					session,
					menu_item: select.value,
					quantity: quantity.value,
					idempotency_key: requestKey("supplement"),
				});
				if (!result || !result.success) throw new Error("Request was not accepted");
				await refresh();
			} catch (error) {
				message(form, "Không thể gửi yêu cầu. Không có khoản tiền hoặc suất nào được tạo.");
			} finally {
				submit.disabled = false;
			}
		});
	}

	async function renderCancellation(root, session, refresh) {
		const form = document.createElement("div");
		form.className = "lunch-extension-form";
		form.dataset.testid = "user-cancellation";
		form.appendChild(textNode("strong", "Yêu cầu hủy sau hạn", ""));
		const orders = document.createElement("div");
		const reason = document.createElement("textarea");
		reason.dataset.testid = "user-cancellation-reason";
		reason.placeholder = "Lý do hủy đăng ký";
		const submit = textNode("button", "Gửi yêu cầu hủy", "lunch-extension-action");
		submit.type = "button";
		form.appendChild(orders);
		form.appendChild(reason);
		form.appendChild(submit);
		root.appendChild(form);

		try {
			const rows = await call(`${extensionMethod}.get_my_cancellable_orders`, { session });
			if (!rows || !rows.length) throw new Error("No cancellable order");
			rows.forEach((row) => {
				const label = document.createElement("label");
				const checkbox = document.createElement("input");
				checkbox.type = "checkbox";
				checkbox.value = row.name;
				label.appendChild(checkbox);
				label.appendChild(document.createTextNode(` ${row.item_name || row.menu_item || row.name}`));
				orders.appendChild(label);
				orders.appendChild(document.createElement("br"));
			});
		} catch (error) {
			submit.disabled = true;
			message(form, "Chỉ hiển thị đơn của bạn sau khi buổi ăn đã đóng hoặc hết hạn.");
			return;
		}

		submit.addEventListener("click", async () => {
			const selected = Array.from(orders.querySelectorAll("input:checked")).map((node) => node.value);
			if (!selected.length) {
				message(form, "Hãy chọn ít nhất một đơn cần hủy.");
				return;
			}
			if (!reason.value.trim()) {
				message(form, "Vui lòng nhập lý do hủy đăng ký.");
				return;
			}
			submit.disabled = true;
			try {
				const result = await call(`${extensionMethod}.submit_cancellation_request`, {
					session,
					lunch_orders: selected,
					reason: reason.value,
					idempotency_key: requestKey("cancellation"),
				});
				if (!result || !result.success) throw new Error("Request was not accepted");
				await refresh();
			} catch (error) {
				message(form, "Không thể gửi yêu cầu. Đơn và số dư ví vẫn chưa thay đổi.");
			} finally {
				submit.disabled = false;
			}
		});
	}

	function managerField(label, control) {
		const wrapper = document.createElement("label");
		wrapper.className = "lunch-extension-manager-field";
		wrapper.appendChild(textNode("span", label));
		wrapper.appendChild(control);
		return wrapper;
	}

	function managerButton(label, className = "lunch-extension-action") {
		const button = textNode("button", label, className);
		button.type = "button";
		return button;
	}

	async function renderManagerActions(root, session, refresh) {
		const section = document.createElement("section");
		section.className = "lunch-extension-manager";
		section.dataset.testid = "manager-actions";
		section.appendChild(textNode("strong", "Quản trị bếp", ""));
		section.appendChild(textNode("p", "Các thao tác dưới đây chỉ dành cho tài khoản đã được backend xác minh quyền quản trị.", "lunch-extension-message"));

		const notice = document.createElement("div");
		const showNotice = (value) => notice.replaceChildren(textNode("p", value, "lunch-extension-message"));
		const toolbar = document.createElement("div");
		toolbar.className = "lunch-extension-manager-toolbar";
		const showSupplement = managerButton("Bổ sung");
		const showCancel = managerButton("Hủy đăng ký", "lunch-extension-secondary");
		toolbar.append(showSupplement, showCancel);
		section.appendChild(toolbar);

		const targetSearch = document.createElement("input");
		targetSearch.dataset.testid = "manager-user-search";
		targetSearch.placeholder = "Tìm người dùng";
		const targetUser = document.createElement("select");
		targetUser.dataset.testid = "manager-user";
		const menuItem = document.createElement("select");
		menuItem.dataset.testid = "manager-menu";
		const quantity = document.createElement("input");
		quantity.type = "number";
		quantity.min = "1";
		quantity.max = "50";
		quantity.value = "1";
		const supplementReason = document.createElement("textarea");
		const supplementSubmit = managerButton("Xác nhận bổ sung");
		const supplementForm = document.createElement("div");
		supplementForm.className = "lunch-extension-form";
		supplementForm.dataset.testid = "manager-supplement";
		supplementForm.hidden = true;
		supplementForm.append(
			managerField("Tìm người dùng", targetSearch),
			managerField("Người dùng", targetUser),
			managerField("Món ăn", menuItem),
			managerField("Số suất", quantity),
			managerField("Lý do", supplementReason),
			supplementSubmit
		);

		const cancelReason = document.createElement("textarea");
		const cancelUser = document.createElement("select");
		cancelUser.dataset.testid = "manager-cancel-user";
		const orders = document.createElement("div");
		orders.className = "lunch-extension-orders";
		const cancelSubmit = managerButton("Xác nhận hủy", "lunch-extension-secondary");
		const cancelForm = document.createElement("div");
		cancelForm.className = "lunch-extension-form";
		cancelForm.dataset.testid = "manager-cancellation";
		cancelForm.hidden = true;
		cancelForm.append(
			textNode("p", "Chọn đúng người dùng, sau đó chọn các Order active cần hoàn tiền.", "lunch-extension-message"),
			managerField("Người dùng", cancelUser),
			orders,
			managerField("Lý do", cancelReason),
			cancelSubmit
		);
		section.append(supplementForm, cancelForm, notice);

		let menuRows = [];
		const renderUsers = (rows) => {
			targetUser.replaceChildren();
			cancelUser.replaceChildren();
			const placeholder = document.createElement("option");
			placeholder.value = "";
			placeholder.textContent = "Chọn người dùng";
			targetUser.appendChild(placeholder);
			cancelUser.appendChild(placeholder.cloneNode(true));
			(rows || []).forEach((row) => {
				const option = document.createElement("option");
				option.value = row.name;
				option.disabled = !Number(row.is_active);
				option.textContent = `${row.full_name || row.real_name || row.name} · ví ${row.wallet_balance || 0}${Number(row.is_active) ? "" : " (inactive)"}`;
				targetUser.appendChild(option);
				cancelUser.appendChild(option.cloneNode(true));
			});
		};
		const loadUsers = async () => {
			try {
				renderUsers(await call("food_order_app.lunch_extensions.admin.admin_search_users", { search_text: targetSearch.value }));
			} catch (error) {
				showNotice("Không tải được danh sách người dùng quản trị.");
			}
		};
		const loadMenuItems = async () => {
			try {
				menuRows = await call("food_order_app.lunch_extensions.admin.admin_get_session_menu_items", { session });
				menuItem.replaceChildren();
				(menuRows || []).forEach((row) => {
					const option = document.createElement("option");
					option.value = row.name;
					option.textContent = `${row.item_name} (${row.price})`;
					menuItem.appendChild(option);
				});
			} catch (error) {
				showNotice("Không tải được menu của buổi ăn.");
			}
		};
		const loadOrders = async () => {
			orders.replaceChildren();
			if (!cancelUser.value) return;
			try {
				const rows = await call("food_order_app.lunch_extensions.admin.admin_get_active_orders", { session, zalo_user: cancelUser.value });
				if (!rows || !rows.length) {
					orders.appendChild(textNode("p", "Không có Order active để hủy.", "lunch-extension-message"));
					return;
				}
				rows.forEach((row) => {
					const label = document.createElement("label");
					const checkbox = document.createElement("input");
					checkbox.type = "checkbox";
					checkbox.dataset.testid = "manager-order";
					checkbox.value = row.name;
					label.append(checkbox, document.createTextNode(` ${row.item_name || row.menu_item || row.name} · Pay ${row.pay_amount || "?"}`));
					orders.append(label, document.createElement("br"));
				});
			} catch (error) {
				showNotice("Không tải được Order active của người dùng đã chọn.");
			}
		};

		showSupplement.addEventListener("click", () => {
			supplementForm.hidden = false;
			cancelForm.hidden = true;
		});
		showCancel.addEventListener("click", async () => {
			cancelForm.hidden = false;
			supplementForm.hidden = true;
			await loadOrders();
		});
		targetSearch.addEventListener("change", loadUsers);
		cancelUser.addEventListener("change", loadOrders);
		supplementSubmit.addEventListener("click", async () => {
			const selectedMenu = menuRows.find((row) => row.name === menuItem.value);
			const count = Number(quantity.value);
			if (!targetUser.value || !selectedMenu || !Number.isInteger(count) || count < 1 || count > 50) {
				showNotice("Hãy chọn người dùng, món ăn và số suất từ 1 đến 50.");
				return;
			}
			if (!window.confirm(`Bổ sung ${count} suất. Tổng tiền hiển thị: ${Number(selectedMenu.price) * count}. Xác nhận?`)) return;
			supplementSubmit.disabled = true;
			try {
				const result = await call(`${extensionMethod}.admin_direct_supplement`, {
					session,
					zalo_user: targetUser.value,
					menu_item: selectedMenu.name,
					quantity: count,
					reason: supplementReason.value,
					idempotency_key: requestKey("manager-supplement"),
				});
				if (!result || !result.success) throw new Error("Manager supplement failed");
				await refresh();
			} catch (error) {
				showNotice("Không thể bổ sung. Server không tạo thay đổi tài chính khi trả lỗi.");
			} finally {
				supplementSubmit.disabled = false;
			}
		});
		cancelSubmit.addEventListener("click", async () => {
			const selectedOrders = Array.from(orders.querySelectorAll("input:checked")).map((node) => node.value);
			if (!cancelUser.value || !selectedOrders.length) {
				showNotice("Hãy chọn người dùng và ít nhất một Order cần hủy.");
				return;
			}
			if (!window.confirm(`Hủy ${selectedOrders.length} Order đã chọn và hoàn theo Pay gốc?`)) return;
			cancelSubmit.disabled = true;
			try {
				const result = await call(`${extensionMethod}.admin_direct_cancel`, {
					session,
					zalo_user: cancelUser.value,
					lunch_orders: selectedOrders,
					reason: cancelReason.value,
					idempotency_key: requestKey("manager-cancel"),
				});
				if (!result || !result.success) throw new Error("Manager cancellation failed");
				await refresh();
			} catch (error) {
				showNotice("Không thể hủy. Order, Refund và ví không bị thay đổi khi server trả lỗi.");
			} finally {
				cancelSubmit.disabled = false;
			}
		});

		const pending = document.createElement("div");
		pending.className = "lunch-extension-pending";
		section.appendChild(pending);
		try {
			const rows = await call(`${extensionMethod}.admin_list_pending_adjustment_requests`, { limit: 50 });
			const relevant = (rows || []).filter((row) => row.session === session);
			if (relevant.length) {
				pending.appendChild(textNode("strong", "Yêu cầu đang chờ", ""));
				relevant.forEach((row) => {
					const item = document.createElement("div");
					item.className = "lunch-extension-pending-item";
					item.dataset.testid = "manager-pending-item";
					item.dataset.request = row.name;
					const detail = row.request_type === "Supplement" ? `${row.menu_item_name || row.menu_item || ""} × ${row.quantity}` : (row.selected_orders || "Order đã chọn");
					item.appendChild(textNode("span", `${row.full_name || row.real_name || row.target_zalo_user}: ${row.request_type} · ${detail}`));
					const approve = managerButton("Duyệt");
					const reject = managerButton("Từ chối", "lunch-extension-secondary");
					approve.dataset.testid = "manager-approve";
					approve.addEventListener("click", async () => {
						approve.disabled = true;
						try {
							await call(`${extensionMethod}.admin_decide_adjustment_request`, { request: row.name, decision: "approve" });
							await refresh();
						} catch (error) {
							showNotice("Không thể duyệt yêu cầu; không có thay đổi một phần.");
						} finally {
							approve.disabled = false;
						}
					});
					reject.dataset.testid = "manager-reject";
					reject.addEventListener("click", async () => {
						const reason = window.prompt("Nhập lý do từ chối");
						if (!reason || !reason.trim()) return;
						try {
							await call(`${extensionMethod}.admin_decide_adjustment_request`, { request: row.name, decision: "reject", rejection_reason: reason.trim() });
							await refresh();
						} catch (error) {
							showNotice("Không thể từ chối yêu cầu.");
						}
					});
					item.append(approve, reject);
					pending.appendChild(item);
				});
			} else {
				pending.appendChild(textNode("p", "Không có yêu cầu chờ trong buổi ăn này.", "lunch-extension-message"));
			}
		} catch (error) {
			pending.appendChild(textNode("p", "Không tải được danh sách yêu cầu chờ.", "lunch-extension-message"));
		}

		await Promise.all([loadUsers(), loadMenuItems()]);
		root.appendChild(section);
	}

	async function mount() {
		const root = document.getElementById("lunch-extension-root");
		const session = new URLSearchParams(window.location.search).get("session");
		if (!root || !session || !window.frappe) return;
		// The server decides whether this isolated extension exists at all. A
		// URL, browser storage, or guest request cannot turn it on.
		const initialCapability = await call(`${extensionMethod}.get_extension_capability`, {}).catch(() => null);
		if (!initialCapability || !initialCapability.enabled) {
			root.replaceChildren();
			root.hidden = true;
			return;
		}
		root.hidden = false;
		root.replaceChildren();
		const widget = document.createElement("section");
		widget.className = "lunch-extension-widget";
		widget.appendChild(textNode("h2", "Thống kê buổi ăn", "lunch-extension-title"));
		root.appendChild(widget);

		const refresh = async () => {
			const capability = await call(`${extensionMethod}.get_extension_capability`, {}).catch(() => null);
			if (!capability || !capability.enabled) {
				root.replaceChildren();
				root.hidden = true;
				return;
			}
			const summaryResponse = await call(summaryMethod, { session }).catch(() => null);
			const summary = summaryResponse && summaryResponse.success ? summaryResponse.data : null;
			widget.replaceChildren(textNode("h2", "Thống kê buổi ăn", "lunch-extension-title"));
			if (summary) {
				const stats = document.createElement("div");
				stats.className = "lunch-extension-stats";
				stats.dataset.testid = "session-summary";
				[
					`Tổng suất: ${summary.total_servings}`,
					`Người đăng ký: ${summary.distinct_users}`,
					`1 suất: ${summary.one_serving_users}`,
					`2+ suất: ${summary.two_or_more_serving_users}`,
				].forEach((value) => stats.appendChild(textNode("span", value)));
				widget.appendChild(stats);
			} else {
				message(widget, "Không tải được thống kê mở rộng. Chức năng cũ vẫn hoạt động.");
			}

			if (capability && capability.can_manage) {
				const link = document.createElement("a");
				link.href = "/app/lunch-statistics";
				link.textContent = "Xem thống kê chi tiết";
				widget.appendChild(link);
				await renderManagerActions(widget, session, refresh);
			}
			if (!capability || !capability.can_request) {
				message(widget, capability && capability.authenticated
					? "Tài khoản chưa có mapping xác thực để gửi yêu cầu bổ sung/hủy."
					: "Yêu cầu bổ sung/hủy chỉ khả dụng sau khi đăng nhập và được xác thực.");
				return;
			}

			await renderSupplement(widget, session, refresh);
			await renderCancellation(widget, session, refresh);
			try {
				const requests = await call(`${extensionMethod}.get_my_adjustment_requests`, { limit: 20 });
				const mine = (requests || []).filter((item) => item.session === session);
				if (mine.length) {
					const list = document.createElement("ul");
					list.className = "lunch-extension-status-list";
				mine.forEach((item) => {
					const rejection = item.status === "Rejected" && item.rejection_reason
						? ` — ${item.rejection_reason}`
						: "";
					list.appendChild(textNode("li", `${item.request_type}: ${item.status}${rejection}`));
				});
					widget.appendChild(list);
				}
			} catch (error) {
				// Status is supplementary; it must never affect legacy vote controls.
			}
		};

		try {
			await refresh();
		} catch (error) {
			message(widget, "Extension tạm thời không sẵn sàng. Chức năng đăng ký cũ không bị ảnh hưởng.");
		}
	}

	if (window.frappe && frappe.ready) frappe.ready(mount);
	else document.addEventListener("DOMContentLoaded", mount);
})();
