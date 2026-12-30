frappe.pages["lunch-adjustments"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Lunch Adjustments"),
		single_column: true,
	});
	const $content = $(wrapper).find(".layout-main-section");
	const escape = (value) => frappe.utils.escape_html(String(value ?? ""));
	const personName = (row) => {
		const clean = (value) => typeof value === "string" ? value.trim() : "";
		const known = clean(row?.display_name);
		const source = clean(row?.name_source);
		if (source === "unknown") return "Chưa có họ tên";
		if (known) return source === "zalo" && !known.startsWith("Tên Zalo: ") ? "Tên Zalo: " + known : known;
		const real = clean(row?.real_name);
		if (real) return real;
		const zalo = clean(row?.zalo_name) || clean(row?.full_name);
		return zalo && !["Không rõ", "Chưa có họ tên"].includes(zalo) ? "Tên Zalo: " + zalo : "Chưa có họ tên";
	};
	const rowsOf = (value) => Array.isArray(value) ? value : Array.isArray(value?.data) ? value.data : [];
	const idempotencyKey = () => {
		if (window.crypto && window.crypto.randomUUID) return `desk-${window.crypto.randomUUID()}`;
		return `desk-${Date.now()}-${Math.random().toString(36).slice(2)}-fallback`;
	};

	$content.html(`
		<div class="lunch-adjustments">
			<div class="form-row">
				<div class="form-group col-md-3"><label>${__("Meal date")}</label><input type="date" class="form-control js-date" /></div>
				<div class="form-group col-md-5"><label>${__("Session")}</label><select class="form-control js-session"><option value="">${__("Select session")}</option></select></div>
				<div class="form-group col-md-4"><label>${__("Zalo user search")}</label><input class="form-control js-user-search" placeholder="${__("Name, department")}" /></div>
			</div>
			<div class="form-group"><label>${__("Target user")}</label><select class="form-control js-user"><option value="">${__("Search then select")}</option></select></div>
			<div class="row">
				<div class="col-md-6"><h4>${__("Direct supplement")}</h4>
					<div class="form-group"><label>${__("Menu item")}</label><select class="form-control js-menu"><option value=""></option></select></div>
					<div class="form-group"><label>${__("Quantity")}</label><input class="form-control js-quantity" type="number" min="1" max="50" value="1" /></div>
					<div class="form-group"><label>${__("Reason")}</label><textarea class="form-control js-supplement-reason"></textarea></div>
					<button class="btn btn-primary js-supplement">${__("Create supplement")}</button>
				</div>
				<div class="col-md-6"><h4>${__("Direct cancellation")}</h4>
					<p class="text-muted">${__("Only active orders after the session is closed or expired are refundable.")}</p>
					<div class="js-orders"></div>
					<div class="form-group"><label>${__("Reason")}</label><textarea class="form-control js-cancel-reason"></textarea></div>
					<button class="btn btn-danger js-cancel">${__("Cancel selected orders")}</button>
				</div>
			</div>
			<div class="lunch-adjustments-pending" style="margin-top: 24px">
				<div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
					<h4>${__("Pending user requests")}</h4>
					<button class="btn btn-default btn-sm js-reload-pending">${__("Refresh")}</button>
				</div>
				<div class="js-pending"></div>
			</div>
			<div class="js-result" style="margin-top: 16px"></div>
		</div>
	`);

	const call = (method, args, callback) => frappe.call({ method, args, freeze: true, callback: ({ message }) => callback(message) });
	const selectedSession = () => $content.find(".js-session").val();
	const selectedUser = () => $content.find(".js-user").val();
	const showResult = (message) => $content.find(".js-result").html(`<pre>${escape(JSON.stringify(message, null, 2))}</pre>`);

	const loadSessions = () => call(
		"food_order_app.lunch_extensions.admin.admin_get_sessions",
		{ order_date: $content.find(".js-date").val() },
		(rows) => {
			const options = [`<option value="">${escape(__("Select session"))}</option>`].concat((rows || []).map((row) =>
				`<option value="${escape(row.name)}">${escape(`${row.date} · ${row.session_name} · ${row.status}`)}</option>`
			));
			$content.find(".js-session").html(options.join(""));
		}
	);

	const loadMenus = () => {
		const session = selectedSession();
		if (!session) return;
		call("food_order_app.lunch_extensions.admin.admin_get_session_menu_items", { session }, (rows) => {
			$content.find(".js-menu").html((rows || []).map((row) =>
				`<option value="${escape(row.name)}" data-price="${escape(row.price)}">${escape(`${row.item_name} (${row.price})`)}</option>`
			).join(""));
		});
	};

	const loadPending = () => call(
		"food_order_app.lunch_extensions.requests.admin_list_pending_adjustment_requests",
		{ limit: 100 },
		(rows) => {
			const items = rowsOf(rows);
			if (!items.length) {
				$content.find(".js-pending").html(`<p class="text-muted">${__("No pending requests")}</p>`);
				return;
			}
			const table = items.map((row) => {
				const user = personName(row);
				const detail = row.request_type === "Supplement"
					? `${row.menu_item_name || row.menu_item || ""} × ${row.quantity}`
					: (row.selected_orders || __("No selected order"));
				return `<tr>
					<td>${escape(row.requested_at)}</td><td>${escape(user)}</td><td>${escape(row.request_type)}</td>
					<td>${escape(detail)}</td><td>${escape(row.reason || "")}</td>
					<td><button class="btn btn-xs btn-primary js-approve" data-request="${escape(row.name)}">${__("Approve")}</button>
					<button class="btn btn-xs btn-danger js-reject" data-request="${escape(row.name)}">${__("Reject")}</button></td>
				</tr>`;
			}).join("");
			$content.find(".js-pending").html(`<div class="table-responsive"><table class="table table-bordered table-sm"><thead><tr>
				<th>${__("Requested")}</th><th>${__("User")}</th><th>${__("Type")}</th><th>${__("Detail")}</th><th>${__("Reason")}</th><th>${__("Action")}</th>
			</tr></thead><tbody>${table}</tbody></table></div>`);
		}
	);

	const decidePending = (request, decision, rejection_reason = null) => call(
		"food_order_app.lunch_extensions.requests.admin_decide_adjustment_request",
		{ request, decision, rejection_reason },
		(message) => { showResult(message); loadPending(); loadOrders(); }
	);

	const loadUsers = () => call(
		"food_order_app.lunch_extensions.admin.admin_search_users",
		{ search_text: $content.find(".js-user-search").val() },
		(rows) => {
			$content.find(".js-user").html([`<option value="">${escape(__("Select user"))}</option>`].concat(rowsOf(rows).map((row) =>
				`<option value="${escape(row.name)}">${escape(`${personName(row)} · balance ${row.wallet_balance || 0}`)}</option>`
			)).join(""));
		}
	);

	const loadOrders = () => {
		const session = selectedSession();
		const zalo_user = selectedUser();
		if (!session || !zalo_user) return $content.find(".js-orders").empty();
		call("food_order_app.lunch_extensions.admin.admin_get_active_orders", { session, zalo_user }, (rows) => {
			if (!(rows || []).length) return $content.find(".js-orders").html(`<p class="text-muted">${__("No active orders")}</p>`);
			$content.find(".js-orders").html((rows || []).map((row) =>
				`<div class="checkbox"><label><input type="checkbox" class="js-order" value="${escape(row.name)}" /> ${escape(`${row.name} · ${row.item_name || row.menu_item} · ${row.pay_amount || "?"}`)}</label></div>`
			).join(""));
		});
	};

	$content.find(".js-date").val(frappe.datetime.get_today());
	$content.on("change", ".js-date", loadSessions);
	$content.on("change", ".js-session", () => { loadMenus(); loadOrders(); });
	$content.on("change", ".js-user", loadOrders);
	$content.on("change", ".js-user-search", loadUsers);
	$content.on("click", ".js-reload-pending", loadPending);
	$content.on("click", ".js-approve", (event) => {
		const request = $(event.currentTarget).data("request");
		frappe.confirm(__("Approve this request?"), () => decidePending(request, "approve"));
	});
	$content.on("click", ".js-reject", (event) => {
		const request = $(event.currentTarget).data("request");
		frappe.prompt(
			[{ fieldname: "reason", fieldtype: "Small Text", label: __("Rejection reason"), reqd: 1 }],
			(values) => decidePending(request, "reject", values.reason),
			__("Reject request"),
			__("Reject")
		);
	});
	$content.on("click", ".js-supplement", () => {
		const session = selectedSession();
		const zalo_user = selectedUser();
		const menu_item = $content.find(".js-menu").val();
		if (!session || !zalo_user || !menu_item) return frappe.msgprint(__("Select session, user, and menu item."));
		const quantity = Number($content.find(".js-quantity").val());
		const price = Number($content.find(".js-menu option:selected").data("price"));
		if (!Number.isInteger(quantity) || quantity < 1 || quantity > 50) return frappe.msgprint(__("Quantity must be between 1 and 50."));
		frappe.confirm(
			__("Create {0} serving(s). Displayed estimate: {1}.", [quantity, frappe.format(price * quantity, { fieldtype: "Currency" })]),
			() => call("food_order_app.lunch_extensions.requests.admin_direct_supplement", {
				session, zalo_user, menu_item, quantity,
				reason: $content.find(".js-supplement-reason").val(),
				idempotency_key: idempotencyKey(),
			}, (message) => { showResult(message); loadOrders(); })
		);
	});
	$content.on("click", ".js-cancel", () => {
		const session = selectedSession();
		const zalo_user = selectedUser();
		const lunch_orders = $content.find(".js-order:checked").map((_, item) => item.value).get();
		if (!session || !zalo_user || !lunch_orders.length) return frappe.msgprint(__("Select session, user, and at least one order."));
		call("food_order_app.lunch_extensions.requests.admin_direct_cancel", {
			session, zalo_user, lunch_orders,
			reason: $content.find(".js-cancel-reason").val(),
			idempotency_key: idempotencyKey(),
		}, (message) => { showResult(message); loadOrders(); });
	});

	loadSessions();
	loadUsers();
	loadPending();
};
