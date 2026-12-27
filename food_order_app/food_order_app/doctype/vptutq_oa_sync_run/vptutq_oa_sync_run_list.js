frappe.listview_settings["VPTUTQ OA Sync Run"] = {
    onload(listview) {
        listview.page.add_inner_button("Đồng bộ người quan tâm OA", () => {
            frappe.call({
                method: "food_order_app.vptutq_events.follower_sync.desk_sync",
                type: "POST",
                freeze: true,
                freeze_message: "Đang ghi nhận yêu cầu đồng bộ…",
                callback(result) {
                    if (result.message) frappe.show_alert({message: "Đã ghi nhận yêu cầu. Xem trạng thái trong danh sách.", indicator: "blue"});
                    listview.refresh();
                }
            });
        });
    }
};
