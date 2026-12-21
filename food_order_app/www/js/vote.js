function confirmCancel() {
    frappe.confirm(
        'Bạn có chắc chắn muốn hủy đăng ký này không? (thao tác này sẽ hủy tất cả các đăng ký của bạn trong ngày hôm nay)',
        () => {
            cancelOrder();
        },
        () => {
            console.log("Người dùng đã suy nghĩ lại.");
        }
    );
}

document.addEventListener("DOMContentLoaded", function() {
    const fromInput = document.getElementById('my-history-from-date');
    const toInput = document.getElementById('my-history-to-date');
    
    const now = new Date();
    
    const todayStr = now.toISOString().split('T')[0];
    if(toInput) toInput.value = todayStr;
    
    const lastMonth = new Date();
    lastMonth.setMonth(now.getMonth() - 1);
    const lastMonthStr = lastMonth.toISOString().split('T')[0];
    if(fromInput) fromInput.value = lastMonthStr;
});

