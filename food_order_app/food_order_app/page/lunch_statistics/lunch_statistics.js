frappe.pages["lunch-statistics"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Lunch Statistics"),
		single_column: true,
	});
	const $content = $(wrapper).find(".layout-main-section");
	$content.html(`
		<div class="lunch-statistics">
			<div class="form-group">
				<label>${__("Month")}</label>
				<input class="form-control js-month" type="month" />
				<button class="btn btn-primary js-load" style="margin-top: 8px">${__("Load")}</button>
			</div>
			<div class="js-summary"></div>
			<h4>${__("Daily summary")}</h4>
			<div class="js-daily"></div>
			<h4>${__("Daily user detail")}</h4>
			<div class="js-details"></div>
		</div>
	`);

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
	const renderTable = (headers, rows) => {
		if (!rows.length) return `<p class="text-muted">${__("No data")}</p>`;
		return `<div class="table-responsive"><table class="table table-bordered">
			<thead><tr>${headers.map((header) => `<th>${escape(header)}</th>`).join("")}</tr></thead>
			<tbody>${rows.map((row) => `<tr>${row.map((value) => `<td>${escape(value)}</td>`).join("")}</tr>`).join("")}</tbody>
		</table></div>`;
	};

	const load = () => {
		const month = $content.find(".js-month").val();
		if (!month) return frappe.msgprint(__("Select a month first."));
		frappe.call({
			method: "food_order_app.lunch_extensions.statistics.admin_get_monthly_statistics",
			args: { month },
			freeze: true,
			callback: ({ message }) => {
				if (!message || !message.success) return;
				const total = message.daily.reduce((sum, row) => sum + Number(row.total_servings || 0), 0);
				const users = message.details.length;
				$content.find(".js-summary").html(
					`<div class="alert alert-info">${__("Total active servings")}: <b>${total}</b> · ${__("Unique day/user records")}: <b>${users}</b></div>`
				);
				$content.find(".js-daily").html(renderTable(
					[__("Meal date"), __("Servings"), __("Users"), __("1 serving"), __("2+ servings")],
					message.daily.map((row) => [row.meal_date, row.total_servings, row.distinct_users, row.one_serving_users, row.two_or_more_serving_users])
				));
				$content.find(".js-details").html(renderTable(
					[__("Meal date"), __("User"), __("Servings"), __("Sessions")],
					message.details.map((row) => [row.meal_date, personName(row), row.servings, (row.sessions || []).join(", ")])
				));
			},
		});
	};

	$content.find(".js-month").val(frappe.datetime.get_today().slice(0, 7));
	$content.on("click", ".js-load", load);
	load();
};
