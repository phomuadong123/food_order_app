/* Shared confirmation dialog for the public VPTUTQ web flows.
 * It deliberately leaves Frappe Desk dialogs untouched. */
(() => {
    "use strict";

    function element(tag, options = {}, text = "") {
        const node = document.createElement(tag);
        Object.entries(options).forEach(([name, value]) => {
            if (value !== undefined && value !== null) node.setAttribute(name, String(value));
        });
        if (text) node.textContent = text;
        return node;
    }

    window.vptutqConfirm = function vptutqConfirm({
        title = "Xác nhận thao tác",
        message,
        confirmLabel = "Xác nhận",
        cancelLabel = "Quay lại",
        intent = "primary",
    }) {
        return new Promise((resolve) => {
            const dialog = element("dialog", { class: "vpt-confirm-dialog", "aria-labelledby": "vpt-confirm-title" });
            const heading = element("h2", { id: "vpt-confirm-title" }, title);
            const close = element("button", { type: "button", class: "vpt-confirm-close", "aria-label": "Đóng" }, "×");
            const body = element("p", { class: "vpt-confirm-message" }, message);
            const cancel = element("button", { type: "button", class: "vpt-confirm-cancel" }, cancelLabel);
            const confirm = element("button", {
                type: "button", class: `vpt-confirm-approve is-${intent}`,
            }, confirmLabel);
            const actions = element("div", { class: "vpt-confirm-actions" });
            const head = element("div", { class: "vpt-confirm-head" });
            let settled = false;

            function finish(accepted) {
                if (settled) return;
                settled = true;
                if (dialog.open) dialog.close();
                dialog.remove();
                resolve(accepted);
            }

            close.addEventListener("click", () => finish(false));
            cancel.addEventListener("click", () => finish(false));
            confirm.addEventListener("click", () => finish(true));
            dialog.addEventListener("cancel", (event) => {
                event.preventDefault();
                finish(false);
            });
            head.append(heading, close);
            actions.append(cancel, confirm);
            dialog.append(head, body, actions);
            document.body.append(dialog);
            dialog.showModal();
            cancel.focus();
        });
    };
})();
