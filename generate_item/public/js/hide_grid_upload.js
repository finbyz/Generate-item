// Hides the child table "Upload" button on every form (core and custom doctypes).
// Only Administrator and System Manager can see and use it. "Download" is not touched.
(function () {
	const boot_user = (frappe.boot && frappe.boot.user) || {};
	const can_upload =
		boot_user.name === "Administrator" || (boot_user.roles || []).includes("System Manager");

	if (can_upload) return;

	// A stylesheet rule covers every grid, including ones rendered or refreshed later,
	// so no doctype list or per-form script is needed.
	const style = document.createElement("style");
	style.id = "hide-grid-upload";
	style.textContent = ".grid-upload { display: none !important; }";
	document.head.appendChild(style);

	// Capture phase: runs before Frappe's own click handler if the button is un-hidden by hand.
	document.addEventListener(
		"click",
		(e) => {
			if (e.target.closest && e.target.closest(".grid-upload")) {
				e.preventDefault();
				e.stopImmediatePropagation();
			}
		},
		true
	);
})();
