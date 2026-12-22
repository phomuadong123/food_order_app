async function confirmCancel() {
    const accepted = await window.vptutqConfirm({
        title: "Xác nhận hủy đăng ký",
        message: "Bạn có chắc muốn hủy toàn bộ đăng ký cơm của hôm nay?",
        confirmLabel: "Hủy đăng ký",
        cancelLabel: "Quay lại",
        intent: "danger",
    });
    if (accepted) cancelOrder();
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

