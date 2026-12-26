/* The product dashboard is server-rendered. JavaScript only filters the
 * displayed menu and revalidates a browser back/forward cache restore. */
(() => {
    "use strict";
    const privatePage = document.getElementById("vpt-home-private");
    if (!privatePage) return;

    // A history restoration must not briefly redisplay another user's menu
    // or stale manager actions. Keep the initial GET/POST navigation native.
    window.addEventListener("pagehide", (event) => {
        if (event.persisted) privatePage.hidden = true;
    });
    window.addEventListener("pageshow", (event) => {
        if (!event.persisted) return;
        privatePage.hidden = true;
        window.location.reload();
    });

    const input = document.getElementById("vpt-home-search");
    const searchBox = document.getElementById("vpt-home-search-box");
    const noResult = document.getElementById("vpt-home-no-result");
    const ownLink = document.getElementById("vpt-home-own-link");
    if (!input || !noResult || !searchBox) return;
    searchBox.hidden = false;
    const normalize = (value) => String(value).normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/đ/g, "d").trim();

    function filter() {
        const query = normalize(input.value);
        const ownMatches = Boolean(ownLink && normalize(ownLink.textContent).includes(query));
        let total = 0;
        for (const group of privatePage.querySelectorAll("[data-home-group]")) {
            let groupCount = 0;
            for (const card of group.querySelectorAll("[data-home-card]")) {
                const show = normalize(card.textContent).includes(query)
                    || (group.id === "vpt-home-invitations" && ownMatches);
                card.hidden = !show;
                groupCount += Number(show);
            }
            group.hidden = !groupCount;
            total += groupCount;
        }
        noResult.hidden = Boolean(total);
    }
    input.addEventListener("input", filter);
    filter();
})();
