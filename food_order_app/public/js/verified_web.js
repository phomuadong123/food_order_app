/* Website calls use the verified cookie identity when the deployment opts in. */
window.foodOrderWebsiteCall = function (options, scope) {
    const enabled = scope === "payment"
        ? document.getElementById("food-order-payment-script")?.dataset.verified === "1"
        : document.getElementById("food-order-website-session")?.dataset.verified === "1";
    if (!enabled) return frappe.call(options);
    const method = options.method;
    const writes = new Set(["food_order_app.api.vote", "food_order_app.api.cancel_vote",
        "food_order_app.payment.preview_payment_request", "food_order_app.payment.read_payment_preview",
        "food_order_app.payment.create_payment_request", "food_order_app.payment.approve_payment_request"]);
    const write = writes.has(method);
    if (!/^(food_order_app\.api\.(vote|cancel_vote|get_user_activation_status|get_order_status|get_my_session_transactions|get_session_votes|get_support_group_info)|food_order_app\.payment\.(check_zalo_admin|get_payment_requests|preview_payment_request|read_payment_preview|create_payment_request|approve_payment_request))$/.test(method)) {
        return frappe.call(options);
    }
    const input = { ...(options.args || {}) };
    // The session-roster endpoint inherits the session-only contract.
    // Other verified endpoints accept a matching ID assertion, never authority.
    if (method === "food_order_app.api.get_session_votes") delete input.zalo_id;
    delete input.isAdmin;
    const query = new URLSearchParams();
    for (const [name, value] of Object.entries(input)) {
        if (value !== undefined && value !== null) query.set(name, value);
    }
    const url = "/api/method/" + method;
    const request = { credentials: "same-origin", cache: "no-store", referrerPolicy: "no-referrer" };
    if (write) {
        const prefix = scope === "payment" ? "lunch_payment_csrf=" : "lunch_vote_csrf=";
        const csrf = document.cookie.split(";").map(value => value.trim())
            .find(value => value.startsWith(prefix))?.slice(prefix.length);
        request.method = "POST";
        request.body = query;
        request.headers = csrf ? { "X-Lunch-Vote-CSRF": decodeURIComponent(csrf) } : {};
    }
    return fetch(write ? url : url + "?" + query, request).then(async response => {
        if (!response.ok) throw new Error("Không thể thực hiện yêu cầu. Vui lòng mở lại đường dẫn từ Zalo.");
        const result = await response.json();
        if (options.callback) options.callback(result);
        return result;
    }).catch(error => {
        if (options.error) options.error(error.message);
        else if (options.callback) frappe.msgprint(error.message);
        else throw error;
    });
};
