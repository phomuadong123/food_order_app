const displayPersonName = row => row?.display_name || row?.real_name ||
        (row?.zalo_name ? "Tên Zalo: " + row.zalo_name : row?.full_name ? "Tên ghi nhận trước đây: " + row.full_name : "Chưa có họ tên");
// Get URL parameters
let params = new URLSearchParams(window.location.search);
const verifiedPayment = document.getElementById("food-order-payment-script")?.dataset.verified === "1";
const zalo_id = params.get('zalo_id');
// Snapshot only the current tab's existing CSRF cookie in memory. Never
// save/log it or render identifiers. The URL ID is an assertion only. Actual server session/owner
// verification remains authoritative on every request.
let paymentSessionCsrf = null;
let paymentIdentityReloading = false;
function currentPaymentCsrf() {
    const prefix = "lunch_payment_csrf=";
    return document.cookie.split(";").map(value => value.trim())
        .find(value => value.startsWith(prefix))?.slice(prefix.length) || null;
}
function reloadPaymentIdentity() {
    if (paymentIdentityReloading) return;
    paymentIdentityReloading = true;
    paymentAccountReady = false;
    concealPaymentPage();
    location.reload();
}
function paymentIdentityCurrent() {
    return !paymentIdentityReloading
        && (paymentSessionCsrf === null || currentPaymentCsrf() === paymentSessionCsrf);
}
function guardPaymentIdentity() {
    if (paymentIdentityCurrent()) return true;
    reloadPaymentIdentity();
    return false;
}
function paymentCall(options) {
    const rejectChanged = () => {
        reloadPaymentIdentity();
        options.error?.("Phiên truy cập đã thay đổi.");
    };
    if (!paymentIdentityCurrent()) { rejectChanged(); return; }
    return window.foodOrderWebsiteCall({...options,
        ...(verifiedPayment ? {args: {...(options.args || {}), zalo_id}} : {}),
        callback: result => {
            if (!paymentIdentityCurrent()) { rejectChanged(); return; }
            options.callback?.(result);
        },
        error: error => {
            if (!paymentIdentityCurrent()) { rejectChanged(); return; }
            if (options.error) options.error(error);
            else if (options.callback) frappe.msgprint(error);
        }
    }, "payment");
}
let isAdmin = false;
let currentApprovalData = {};
let approvalDialog = null;

// Keep the quote and receipt private to this payment page. The server binds
// the opaque preview_token to the verified site/owner, amount and reference.
const paymentRecoveryKey = "vptutq.payment.unresolved.v1";
const paymentRecoveryLimit = 4;
let paymentAccountReady = false;
let paymentPhase = "idle";
let paymentPreview = null;
let paymentRecoveryStored = false;

const paymentElement = id => document.getElementById(id);
function showPaymentStatus(message, focus = false) {
    paymentElement("payment-submit-status").textContent = message;
    if (focus) paymentElement("payment-submit-status").focus();
}
function updatePaymentControls() {
    const idle = paymentPhase === "idle";
    const ready = paymentPhase === "preview" || paymentPhase === "restored-preview";
    const editable = ready || paymentPhase === "expired-preview";
    const retry = paymentPhase === "retry", check = paymentPhase === "unresolved";
    const amount = paymentElement("deposit-amount");
    amount.disabled = !paymentAccountReady;
    amount.readOnly = !idle;
    const generate = paymentElement("generate-qr-btn");
    generate.hidden = !idle && paymentPhase !== "preparing";
    generate.disabled = !paymentAccountReady || !idle;
    const edit = paymentElement("edit-payment-btn");
    edit.hidden = !editable && paymentPhase !== "confirming" && paymentPhase !== "editing-confirm";
    edit.disabled = !editable;
    const confirm = paymentElement("confirm-payment-btn");
    confirm.hidden = !ready && paymentPhase !== "confirming";
    confirm.disabled = !ready;
    const recover = paymentElement("retry-payment-btn");
    recover.hidden = !retry && !check && paymentPhase !== "retry-confirming";
    recover.disabled = !retry && !check;
    recover.textContent = retry ? "Gửi lại cùng yêu cầu" : "Kiểm tra lại yêu cầu";
}
const paymentAmountText = value => new Intl.NumberFormat("vi-VN").format(value) + " đồng";
function validAmount(value) {
    return /^[0-9]+$/.test(String(value)) && Number.isSafeInteger(Number(value))
        && Number(value) >= 10000 && Number(value) <= 100000000;
}
function validReference(value) {
    return typeof value === "string" && value.length > 0 && value.length <= 128 && !/[\u0000-\u001f\u007f]/.test(value);
}
function validToken(value) {
    return typeof value === "string" && value.length > 0 && value.length <= 8192
        && /^v2\.[A-Za-z0-9_-]+={0,2}$/.test(value);
}
function quoteIdentity(data) {
    return validAmount(data?.amount) && typeof data.reference === "string" && /^VP-[A-F0-9]{24}$/.test(data.reference)
        ? {amount: Number(data.amount), reference: data.reference} : null;
}
function showQuoteReference(quote) {
    const label = paymentElement("payment-preview-reference");
    label.hidden = !quote?.reference;
    label.textContent = quote?.reference
        ? "Mã tham chiếu: " + quote.reference + " · " + paymentAmountText(quote.amount) : "";
}
function clearQrDisplay() {
    paymentElement("qr-container").hidden = true;
    paymentElement("qr-code").removeAttribute("src");
    paymentElement("bank-info").textContent = "";
    paymentElement("preview-payment-amount").textContent = "";
    paymentElement("preview-payment-expiry").textContent = "";
}
function storedQuotes() {
    const raw = sessionStorage.getItem(paymentRecoveryKey);
    if (raw == null) return [];
    // Store only the server-issued opaque protocol token +
    // whether the user already explicitly confirmed; never decoded bank,
    // actor, amount, reference or QR data in this tab.
    let rows;
    rows = JSON.parse(raw);
    if (!Array.isArray(rows) || rows.length > paymentRecoveryLimit
        || new Set(rows.map(row => row?.token)).size !== rows.length
        || rows.some(row => !row || Object.keys(row).length !== 2
            || !validToken(row.token) || typeof row.attempted !== "boolean")) throw new Error();
    return rows;
}
function writeStoredQuotes(rows) {
    if (rows.length) sessionStorage.setItem(paymentRecoveryKey, JSON.stringify(rows));
    else sessionStorage.removeItem(paymentRecoveryKey);
}
function storeRecoveryToken(token, attempted) {
    try {
        const rows = storedQuotes();
        const prior = rows.find(row => row.token === token);
        // Confirmation intent may advance, never revert a previously
        // confirmed quote into a dismissible unconfirmed quote.
        if (prior?.attempted) attempted = true;
        if (!prior && rows.length >= paymentRecoveryLimit) return false;
        writeStoredQuotes([...rows.filter(row => row.token !== token), {token, attempted}]);
        paymentRecoveryStored = storedQuotes().some(row => row.token === token && row.attempted === attempted);
        return paymentRecoveryStored;
    } catch { paymentRecoveryStored = false; return false; }
}
function clearRecoveryToken(token) {
    try {
        writeStoredQuotes(storedQuotes().filter(row => row.token !== token));
        if (storedQuotes().some(row => row.token === token)) return false;
        paymentRecoveryStored = false;
        return true;
    } catch { return false; }
}
// A persisted Back/Forward restoration or returning from a banking app must
// not expose an old actor's QR, quote, queue, or confirmation dialog.
function concealPaymentPage() {
    paymentElement("payment-private-page").hidden = true;
    paymentElement("myCustomModal").style.display = "none";
    document.querySelectorAll(".vpt-confirm-dialog[open]").forEach(dialog => dialog.close());
}
let paymentConcealed = false;
window.addEventListener("pagehide", event => {
    if (event.persisted) concealPaymentPage();
});
window.addEventListener("pageshow", event => {
    if (event.persisted) {
        concealPaymentPage();
        location.reload();
    }
});
document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
        // Quote is already stored before displaying QR. On returning, a
        // fresh verified page will read it using the current authenticated
        // actor, never submit it. Re-auth also protects existing history.
        paymentConcealed = true;
        concealPaymentPage();
    } else if (paymentConcealed) {
        concealPaymentPage();
        location.reload();
    }
});
window.addEventListener("beforeunload", event => {
    if (!paymentRecoveryStored && paymentPreview?.token) {
        event.preventDefault();
        event.returnValue = "";
    }
});
function paymentRequest(method, args) {
    return new Promise((resolve, reject) => paymentCall({
        method: "food_order_app.payment." + method, args,
        callback: response => resolve(response?.message),
        error: () => reject(new Error())
    }));
}

frappe.ready(function() {
    updatePaymentControls();
    paymentElement("deposit-amount").addEventListener("input", () => {
        if (validAmount(paymentElement("deposit-amount").value)) setPaymentAmountError("");
    });
    paymentSessionCsrf = verifiedPayment ? currentPaymentCsrf() : null;
    if (!verifiedPayment || !paymentSessionCsrf) {
        showPaymentStatus("Vui lòng mở lại đường dẫn nạp tiền từ Zalo.");
        return;
    }
    paymentCall({
        method: "food_order_app.payment.check_zalo_admin",
        args: {},
        callback: function(r) {
            if (r.message?.status !== "success" || !r.message.full_name) {
                showPaymentStatus("Không xác định được tài khoản. Vui lòng mở lại đường dẫn từ Zalo.");
                return;
            }
            isAdmin = Boolean(r.message.is_admin);
            if (isAdmin) {
                paymentElement("lock-modal-title").textContent = "Duyệt các yêu cầu nạp tiền, Quản trị viên: (" + displayPersonName(r.message) + ")";
            } else {
                paymentElement("lock-modal-title").textContent = "Thực hiện giao dịch thêm tiền vào ví của bạn: " + displayPersonName(r.message) + ".";
            }
            paymentAccountReady = true;
            // A tab may retain quotes from another login. Read each through
            // the owner-checked endpoint; mismatches never reveal data or
            // erase the other account's quote.
            scanRecoveryQuotes();
            loadPaymentRequests(0, isAdmin);
        },
        error: () => showPaymentStatus("Không tải được thông tin tài khoản. Vui lòng mở lại đường dẫn từ Zalo.")
    });
});

function setPaymentAmountError(message) {
    paymentElement("deposit-amount-error").textContent = message;
    paymentElement("deposit-amount").setAttribute("aria-invalid", String(Boolean(message)));
}
function resetUnsubmittedPreview() {
    paymentPreview = null;
    paymentRecoveryStored = false;
    clearQrDisplay();
    showQuoteReference(null);
    paymentPhase = "idle";
    updatePaymentControls();
}
async function generateQR() {
    if (!paymentAccountReady || !guardPaymentIdentity() || paymentPhase !== "idle") return;
    const amountInput = paymentElement("deposit-amount");
    if (!validAmount(amountInput.value)) {
        setPaymentAmountError("Nhập số tiền nguyên từ 10.000 đến 100.000.000 đồng.");
        amountInput.focus();
        return;
    }
    setPaymentAmountError("");
    const amount = Number(amountInput.value);
    paymentPhase = "preparing";
    updatePaymentControls();
    showPaymentStatus("Đang tạo mã QR…");
    try {
        const data = await paymentRequest("preview_payment_request", {amount});
        const quote = quoteIdentity(data);
        if (!data?.success || !quote || quote.amount !== amount || !validToken(data.preview_token)
            || typeof data.qr_code !== "string" || !/^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(data.qr_code)
            || typeof data.bank_info !== "string" || !data.bank_info.trim()
            || typeof data.expires_at !== "string" || !/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(data.expires_at)) throw new Error();
        // Persist before revealing any information that could be used for
        // transfer. On storage refusal/full capacity, expose no QR at all.
        if (!storeRecoveryToken(data.preview_token, false)) {
            resetUnsubmittedPreview();
            showPaymentStatus("Không lưu được phiếu trên thẻ trình duyệt này. Chưa hiển thị mã QR. Vui lòng kiểm tra lại các phiếu chưa đối soát hoặc liên hệ quản trị viên.", true);
            return;
        }
        paymentPreview = {...quote, token: data.preview_token, attempted: false};
        paymentElement("qr-code").src = data.qr_code;
        paymentElement("bank-info").textContent = data.bank_info;
        paymentElement("bank-info").style.whiteSpace = "pre-line";
        paymentElement("preview-payment-amount").textContent = "Số tiền: " + paymentAmountText(amount);
        paymentElement("preview-payment-expiry").textContent = "Mã có hạn đến "
            + data.expires_at.slice(11, 16) + ", " + data.expires_at.slice(0, 10).split("-").reverse().join("/")
            + " (giờ Việt Nam). Nếu đã chuyển khoản, không tạo mã mới.";
        paymentElement("qr-container").hidden = false;
        showQuoteReference(quote);
        paymentPhase = "preview";
        updatePaymentControls();
        showPaymentStatus("Mã QR đã được tạo để xem. Chưa gửi yêu cầu duyệt. Hãy giữ mã tham chiếu để đối chiếu nếu cần; chỉ sửa số tiền khi chưa chuyển khoản.");
        paymentElement("confirm-payment-btn").focus();
    } catch {
        if (paymentPreview?.token) await recoverPayment();
        else {
            resetUnsubmittedPreview();
            showPaymentStatus("Không tạo được mã QR. Vui lòng kiểm tra thông tin và thử lại.", true);
        }
    }
}

async function editPaymentAmount() {
    if (!guardPaymentIdentity()) return;
    if (!["preview", "restored-preview", "expired-preview"].includes(paymentPhase)
        || !paymentPreview || paymentPreview.attempted) return;
    const previous = paymentPhase, quote = paymentPreview;
    paymentPhase = "editing-confirm";
    updatePaymentControls();
    let accepted = false;
    try {
        accepted = await window.vptutqConfirm({
            title: "Sửa số tiền nạp",
            message: "Chỉ bỏ phiếu đang xem nếu bạn chưa chuyển khoản theo mã tham chiếu này. Bạn xác nhận chưa chuyển khoản?",
            confirmLabel: "Chưa chuyển khoản, sửa số tiền", cancelLabel: "Quay lại",
        });
    } catch { /* retain quote on confirmation error */ }
    if (!accepted) {
        paymentPhase = previous;
        updatePaymentControls();
        paymentElement("edit-payment-btn").focus();
        return;
    }
    // Revalidate the current owner immediately before removing local
    // recovery state. An account switch in another tab must not let the
    // current actor erase a previously displayed quote belonging to another.
    prepareRecoveryView();
    try {
        const data = await paymentRequest("read_payment_preview", {preview_token: quote.token});
        const current = quoteIdentity(data);
        const discardable = current && current.amount === quote.amount && current.reference === quote.reference
            && (data.success && data.status === "Preview" || data.code === "preview_expired");
        if (!discardable) {
            if (data?.code === "preview_invalid") reloadPaymentIdentity();
            else applyPaymentReadback(data);
            return;
        }
    } catch { readFailure(); return; }
    if (!clearRecoveryToken(quote.token)) {
        paymentPreview = quote;
        paymentElement("deposit-amount").value = String(quote.amount);
        showQuoteReference(quote);
        paymentPhase = previous === "expired-preview" ? previous : "restored-preview";
        updatePaymentControls();
        showPaymentStatus("Không bỏ được phiếu trên thẻ này. Vui lòng giữ nguyên phiếu và thử lại.", true);
        return;
    }
    resetUnsubmittedPreview();
    showPaymentStatus("Đã bỏ phiếu chưa chuyển khoản. Nhập lại số tiền để tạo mã mới.");
    paymentElement("deposit-amount").focus();
}
function paymentFinished(data, quote) {
    const states = {Pending: "Yêu cầu đã được gửi và đang chờ duyệt.",
        Approved: "Yêu cầu đã được duyệt.", Rejected: "Yêu cầu đã bị từ chối."};
    const confirmed = quoteIdentity(data);
    if (!data?.success || !Object.prototype.hasOwnProperty.call(states, data.status)
        || !validReference(data.payment_request) || !confirmed || confirmed.amount !== quote.amount
        || confirmed.reference !== quote.reference) return false;
    const cleared = clearRecoveryToken(paymentPreview.token);
    clearQrDisplay();
    showQuoteReference(quote);
    paymentPreview = null;
    paymentPhase = cleared ? "idle" : "blocked";
    updatePaymentControls();
    paymentElement("deposit-amount").value = "";
    const processed = data.status === "Approved" && validAmount(data.processed_amount)
        ? " Số tiền đã duyệt: " + paymentAmountText(Number(data.processed_amount)) + "." : "";
    showPaymentStatus(states[data.status] + " Mã yêu cầu: " + data.payment_request + "." + processed
        + " Khoản nạp chỉ được cộng vào ví sau khi quản trị viên duyệt. Kiểm tra trạng thái tại Lịch sử nạp tiền."
        + (cleared ? "" : " Không xóa được thông tin khôi phục trên thẻ này; vui lòng tải lại để kiểm tra."), true);
    loadPaymentRequests(0, isAdmin);
    return true;
}
function blockedPayment(message, quote) {
    clearQrDisplay();
    showQuoteReference(quote);
    paymentPhase = "blocked";
    updatePaymentControls();
    showPaymentStatus(message, true);
}
function prepareRecoveryView() {
    paymentPhase = "recovering";
    clearQrDisplay();
    showQuoteReference(null);
    paymentElement("deposit-amount").value = "";
    updatePaymentControls();
    showPaymentStatus("Đang kiểm tra phiếu nạp tiền…");
}
function readFailure() {
    paymentPhase = "unresolved";
    updatePaymentControls();
    showPaymentStatus("Chưa đối soát được phiếu. Kiểm tra lại; nếu đã chuyển khoản, không tạo mã mới hoặc chuyển khoản lần nữa.", true);
}
function applyPaymentReadback(data) {
    const quote = quoteIdentity(data);
    const token = paymentPreview.token, attempted = paymentPreview.attempted;
    if (quote && paymentPreview.reference &&
        (quote.reference !== paymentPreview.reference || quote.amount !== paymentPreview.amount)) {
        blockedPayment("Không thể đối chiếu thông tin yêu cầu. Vui lòng liên hệ quản trị viên. Không chuyển khoản lần nữa.", null);
        return;
    }
    if (quote && paymentFinished(data, quote)) return;
    if (data?.success && data.status === "Preview" && quote) {
        paymentPreview = {...quote, token, attempted};
        paymentElement("deposit-amount").value = String(quote.amount);
        showQuoteReference(quote);
        paymentPhase = attempted ? "retry" : "restored-preview";
        updatePaymentControls();
        showPaymentStatus(attempted
            ? "Yêu cầu chưa được ghi nhận. Nếu bạn đã chuyển khoản, gửi lại cùng yêu cầu; không chuyển khoản lần nữa."
            : "Đã khôi phục phiếu đang xem, chưa gửi yêu cầu. Nếu đã chuyển khoản, chọn Đã thanh toán để gửi đúng phiếu; nếu chưa, chỉ sửa sau khi xác nhận chưa chuyển khoản.", true);
        return;
    }
    if (data?.code === "preview_conflict") {
        if (quote) paymentPreview = {...quote, token, attempted};
        blockedPayment("Thông tin yêu cầu chưa đối soát được. Vui lòng liên hệ quản trị viên để đối chiếu. Không chuyển khoản lần nữa.", quote);
        return;
    }
    if (data?.code === "preview_expired" && quote) {
        paymentPreview = {...quote, token, attempted};
        paymentElement("deposit-amount").value = String(quote.amount);
        showQuoteReference(quote);
        if (!attempted) {
            paymentPhase = "expired-preview";
            updatePaymentControls();
            showPaymentStatus("Mã đã hết hạn và chưa gửi yêu cầu. Nếu đã chuyển khoản, hãy liên hệ quản trị viên với mã tham chiếu; chỉ bỏ phiếu khi xác nhận chưa chuyển khoản.", true);
        } else blockedPayment("Mã đã hết hạn và yêu cầu chưa được gửi. Nếu đã chuyển khoản, hãy liên hệ quản trị viên với mã tham chiếu để đối chiếu. Không chuyển khoản lần nữa.", quote);
        return;
    }
    throw new Error();
}
async function scanRecoveryQuotes() {
    if (!paymentAccountReady) return;
    prepareRecoveryView();
    let rows;
    try { rows = storedQuotes(); }
    catch {
        paymentPreview = null;
        blockedPayment("Không đọc được thông tin khôi phục trên thẻ này. Nếu đã chuyển khoản, vui lòng liên hệ quản trị viên để đối chiếu.", null);
        return;
    }
    for (const row of rows) {
        paymentPreview = row;
        paymentRecoveryStored = true;
        try {
            const data = await paymentRequest("read_payment_preview", {preview_token: row.token});
            // It may belong to a previous account on the same tab. Keep
            // opaque state and check other quotes; never show its fields.
            if (data?.code === "preview_invalid") continue;
            applyPaymentReadback(data);
            return;
        } catch { readFailure(); return; }
    }
    resetUnsubmittedPreview();
    showPaymentStatus(rows.length
        ? "Không tìm thấy phiếu khôi phục của tài khoản hiện tại. Nếu đã chuyển khoản bằng tài khoản khác, hãy mở lại đúng tài khoản để tiếp tục hoặc liên hệ quản trị viên."
        : "");
}
async function recoverPayment() {
    if (!paymentPreview?.token || !paymentAccountReady) return;
    prepareRecoveryView();
    try {
        const data = await paymentRequest("read_payment_preview", {preview_token: paymentPreview.token});
        if (data?.code === "preview_invalid") {
            // The page previously displayed this actor's quote or history.
            // Conceal and obtain fresh identity; stored tokens stay untouched.
            // Initial recovery scan handles foreign tokens without reloading.
            reloadPaymentIdentity();
            return;
        }
        applyPaymentReadback(data);
    } catch { readFailure(); }
}

async function confirmPayment() {
    if (!guardPaymentIdentity()) return;
    if (!["preview", "restored-preview"].includes(paymentPhase) || !paymentPreview || paymentPreview.attempted) return;
    if (Number(paymentElement("deposit-amount").value) !== paymentPreview.amount) {
        paymentElement("deposit-amount").value = String(paymentPreview.amount);
        showPaymentStatus("Số tiền của phiếu không thay đổi. Nếu chưa chuyển khoản, dùng chức năng Sửa số tiền để bỏ phiếu có xác nhận.", true);
        return;
    }
    await submitConfirmedQuote(false);
}
async function retryPayment() {
    if (!guardPaymentIdentity()) return;
    if (paymentPhase === "unresolved") await recoverPayment();
    else if (paymentPhase === "retry" && paymentPreview?.reference) await submitConfirmedQuote(true);
}
async function submitConfirmedQuote(retry) {
    const acceptedPhase = paymentPhase;
    if ((retry ? acceptedPhase !== "retry" : !["preview", "restored-preview"].includes(acceptedPhase)) || !paymentPreview) return;
    const quote = paymentPreview;
    paymentPhase = retry ? "retry-confirming" : "confirming";
    updatePaymentControls();
    let accepted = false;
    try {
        accepted = await window.vptutqConfirm({
            title: retry ? "Gửi lại yêu cầu nạp tiền" : "Xác nhận gửi yêu cầu nạp tiền",
            message: retry
                ? "Gửi lại đúng yêu cầu " + paymentAmountText(quote.amount) + " đã chuyển khoản? Không chuyển khoản lần nữa."
                : "Bạn đã chuyển khoản " + paymentAmountText(quote.amount) + " theo mã tham chiếu của phiếu này? Xác nhận sẽ gửi yêu cầu cho quản trị viên kiểm tra.",
            confirmLabel: retry ? "Gửi lại cùng yêu cầu" : "Gửi yêu cầu",
            cancelLabel: "Quay lại",
        });
    } catch { /* no submission if confirmation cannot be shown */ }
    if (!accepted) {
        paymentPhase = acceptedPhase;
        updatePaymentControls();
        paymentElement(retry ? "retry-payment-btn" : "confirm-payment-btn").focus();
        return;
    }
    // The quote was stored before transfer information appeared. Record
    // explicit confirmation intent before the first business write.
    paymentPhase = "sending";
    paymentPreview = {...quote, attempted: true};
    storeRecoveryToken(quote.token, true);
    clearQrDisplay();
    updatePaymentControls();
    showPaymentStatus("Đang gửi yêu cầu duyệt…" + (paymentRecoveryStored ? "" : " Vui lòng giữ trang này mở."));
    try {
        const data = await paymentRequest("create_payment_request", {preview_token: quote.token});
        if (paymentFinished(data, quote)) return;
        // Resolve all negative and uncertain outcomes through owner-checked
        // readback. Never generate a replacement QR automatically.
    } catch { /* same-token readback follows; never repeat a mutation blindly */ }
    await recoverPayment();
}
let currentPage = 0;
const pageSize = 10;

function vietnamBusinessDate(now = new Date()) {
    const parts = new Intl.DateTimeFormat("en-GB", {
        timeZone: "Asia/Ho_Chi_Minh", year: "numeric", month: "2-digit", day: "2-digit"
    }).formatToParts(now);
    const value = name => parts.find(part => part.type === name)?.value;
    return value("year") + "-" + value("month") + "-" + value("day");
}

function priorBusinessDay(day, offset) {
    const d = new Date(day + "T00:00:00Z");
    d.setUTCDate(d.getUTCDate() - offset);
    return d.toISOString().slice(0, 10);
}

function loadPaymentRequests(page = 0, is_admin = false) {
    currentPage = page;
    let fromDate = document.getElementById('trans-from-date').value;
    let toDate = document.getElementById('trans-to-date').value;

    // Use the kitchen's ICT calendar, independent of browser/UTC date.
    if (!toDate) {
        toDate = vietnamBusinessDate();
    }
    if (!fromDate) {
        fromDate = priorBusinessDay(toDate, 30);
    }

    const offset = currentPage * pageSize;

    paymentCall({
        method: 'food_order_app.payment.get_payment_requests',
        args: {
            zalo_id: zalo_id,
            from_date: fromDate,
            to_date: toDate,
            limit: pageSize,
            offset: offset,
            isAdmin:  is_admin ? is_admin : isAdmin
        },
        callback: function(r) {
            if (r.message && r.message.success) {
                renderTable(r.message.data, r.message.user_info);
                renderPagination(r.message.total_count);
            }
        }
    });
}

function paymentHistoryReference(value) {
    return typeof value === "string" && /^VP-[A-F0-9]{24}$/.test(value) ? value : "—";
}
function renderTable(requests, userInfo) {
    const container = document.getElementById('payment-request-list');
    if (!requests || requests.length === 0) {
        container.innerHTML = '<div class="empty-message">Không có dữ liệu</div><div id="pagination-controls" class="pagination"></div>';
        return;
    }

    const isAdmin = userInfo?.roles === "Admin";

    let html = `
        <table class="payment-request-table">
            <thead>
                <tr>
                    <th scope="col">Tên Người dùng</th>
                    <th scope="col">Mã tham chiếu</th>
                    <th scope="col">Số tiền</th>
                    <th scope="col">Trạng thái</th>
                    <th scope="col">Ghi chú</th>
                    <th scope="col">Thời gian</th>
                    <th scope="col">Người xử lý</th>
                    ${isAdmin ? '<th scope="col">Hành động</th>' : ''}
                </tr>
            </thead>
            <tbody>
    `;

    requests.forEach(req => {
        const amount = new Intl.NumberFormat('vi-VN', { style: 'currency', currency: 'VND' }).format(req.amount);
        const createDate = frappe.datetime.str_to_user(req.creation);
        const statusInfo = formatStatus(req.status);
        
        html += `
            <tr>
                <td>${frappe.utils.escape_html(displayPersonName(req))}</td>
                <td style="white-space:nowrap;">${frappe.utils.escape_html(paymentHistoryReference(req.reference))}</td>
                <td style="color: #28a745; font-weight:600">${amount}</td>
                <td><span class="payment-state" style="background-color: ${statusInfo.color}; color: white; border: none; padding: 5px 10px; border-radius: 3px;">${frappe.utils.escape_html(statusInfo.text || "")}</span></td>
                <td>${frappe.utils.escape_html(req.notes || "-")}</td>
                <td>${createDate}</td>
                <td>${frappe.utils.escape_html(req.approved_at ? req.processor_name || "Không ghi nhận người thực hiện" : "—")}</td>
                ${isAdmin ? `
                    <td>
                        <button class="btn-approve ${statusInfo.disabled ? 'disabled' : ''}" ${statusInfo.disabled ? 'disabled' : ''} data-payment-row="${requests.indexOf(req)}">
                            Duyệt
                        </button>
                    </td>
                ` : ''}
            </tr>
        `;
    });

    html += '</tbody></table><div id="pagination-controls" class="pagination"></div>';
    container.innerHTML = html;
    container.querySelectorAll("[data-payment-row]").forEach(button => {
        const req = requests[Number(button.dataset.paymentRow)];
        button.addEventListener("click", () => {
            const amount = new Intl.NumberFormat("vi-VN", { style: "currency", currency: "VND" }).format(req.amount);
            openApprovalModal(req.name, amount, req.user, displayPersonName(req), req.reference);
        });
    });
}

function formatStatus(status) {
    const s = status ? status.toLowerCase() : "";
    
    let config = {
        text: status,
        color: "#36464e"
    };

    if (s === "pending") {
        config = { text: "Chờ duyệt", color: "#70501c"}; // Vàng
    } else if (s === "approved") {
        config = { text: "Đã duyệt", color: "#246147" , disabled: true};  // Xanh lá
    } else if (s === "rejected") {
        config = { text: "Đã từ chối", color: "#cf304a", disabled: true };   // Đỏ
    }

    return config;
}

function renderPagination(totalCount) {
    const totalPages = Math.ceil(totalCount / pageSize);
    let html = `<div class="pagination-info">Tổng: ${totalCount} bản ghi</div><div class="page-buttons">`;

    // Nút Previous
    html += `<button ${currentPage === 0 ? 'disabled' : ''} onclick="loadPaymentRequests(${currentPage - 1}, ${isAdmin})">Trước</button>`;

    // Hiển thị số trang (VD: Trang 1 / 5)
    html += `<span> Trang ${currentPage + 1} / ${totalPages || 1} </span>`;

    // Nút Next
    html += `<button ${currentPage >= totalPages - 1 ? 'disabled' : ''} onclick="loadPaymentRequests(${currentPage + 1}, ${isAdmin})">Sau</button>`;
    html += `</div>`;
    document.getElementById('pagination-controls').innerHTML = html;
}


function openApprovalModal(requestId, amount, user, full_name, reference) {
    if (!guardPaymentIdentity()) return;
    // Lưu thông tin
    currentApprovalData = { requestId: requestId, amount: amount, user: user };
    
    // Đổ dữ liệu vào HTML bằng JS thuần
    document.getElementById('m-id').innerText = requestId;
    document.getElementById('m-reference').textContent = paymentHistoryReference(reference);
    document.getElementById('m-amount').innerText = amount;
    document.getElementById('m-user').innerText = full_name;
    document.getElementById('pure-notes').value = '';
    document.getElementById('pure-price').value = amount.replace(/[^0-9]/g, ''); 

    // Hiển thị modal (dùng flex để căn giữa)
    document.getElementById('myCustomModal').style.display = 'flex';
}

function closeMyModal() {
    document.getElementById('myCustomModal').style.display = 'none';
}

function handleAction(status) {
    const notes = document.getElementById('pure-notes').value;
    
    // Gọi hàm submitApproval của bạn
    if (typeof submitApproval === "function") {
        submitApproval(status, notes);
    } else {
        console.error("Payment decision handler unavailable");
    }

    // Đóng modal sau khi thực hiện
    closeMyModal();
}

// Surface the existing business outcomes, not arbitrary transport or server error payloads.
function paymentDecisionError(message) {
    const businessErrors = new Set([
        "Yêu cầu này đã được xử lý.",
        "Yêu cầu đã có giao dịch. Vui lòng đối soát trước khi xử lý.",
        "Không tìm thấy ví của người yêu cầu.",
        "Bạn không có quyền duyệt yêu cầu nạp tiền.",
        "Không thể xử lý yêu cầu nạp tiền."
    ]);
    if (businessErrors.has(message)) return message;
    if (message === "Zalo ID is required") return "Không xác định được tài khoản. Vui lòng mở lại đường dẫn.";
    if (message === "Invalid parameters") return "Thông tin yêu cầu chưa hợp lệ.";
    return "Không thể xử lý yêu cầu nạp tiền. Vui lòng kiểm tra lại danh sách yêu cầu.";
}

function submitApproval(action, notes) {
    if (!currentApprovalData.requestId) {
        frappe.msgprint('Có lỗi xảy ra');
        return;
    }

    notes = notes || '';
    let price = document.getElementById('pure-price').value;

    paymentCall({
        method: 'food_order_app.payment.approve_payment_request',
        args: {
            payment_request_id: currentApprovalData.requestId,
            zalo_id: zalo_id,
            action: action,
            notes: notes,
            price: price
        },
        callback: function(r) {
            if (r.message && r.message.success) {
                frappe.msgprint(r.message.message);
                closeMyModal();
                loadPaymentRequests(); // Tải lại trang sau khi duyệt
            } else {
                frappe.msgprint(paymentDecisionError(r.message?.message));
            }
        },
        error: function(err) {
            console.error("Payment decision request failed");
            frappe.msgprint("Chưa xác nhận được kết quả. Vui lòng kiểm tra lại danh sách yêu cầu trước khi thử lại.");
        }
    });
}

function getTransactionTypeLabel(type) {
    switch(type) {
        case 'Deposit':
            return 'Nạp tiền';
        case 'Pay':
            return 'Trừ tiền';
        case 'Refund':
            return 'Hoàn tiền';
        default:
            return type;
    }
}

function goBack() {
    window.history.back();
}
