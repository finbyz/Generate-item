// Copyright (c) 2026, Finbyz and contributors
// For license information, please see license.txt

// Pages are read only in full screen, and are black there unless a person is holding the mouse button,
// a finger or the Space key. AI tools click and take their screenshot as separate steps, so they capture
// black pages. Browsers cannot block capture while someone is reading.

frappe.ui.form.on("SOP", {
	onload(frm) {
		if (frm.is_new() && !frappe.model.can_create("SOP")) {
			frappe.set_route("List", "SOP");
			frappe.show_alert({ message: __("You are not permitted to create an SOP."), indicator: "red" });
		}
	},
	refresh(frm) {
		// Readers only read: no share, assign, tags or comments
		$(frm.wrapper).toggleClass("sop-reader", !frm.perm[0]?.write);
		setup_hold_to_read();
		show_sop(frm);
	},
});

let pages = []; // { canvas, image, near }
let reading = false;
let keys; // Pages are encrypted for this key pair. The private key cannot be read by any script.

async function show_sop(frm) {
	const $wrapper = frm.get_field("viewer").$wrapper;
	const key = frm.is_new() ? "" : `${frm.doc.name}:${frm.doc.modified}`;
	if ($wrapper.data("sop-key") === key) return;
	$wrapper.data("sop-key", key).empty();
	pages = [];
	if (!key) return;

	if (navigator.webdriver) {
		$wrapper.text(__("SOPs cannot be opened in an automated browser."));
		return;
	}

	const sop = frm.doc.name;
	const { message: sizes } = await frappe.call({
		method: "generate_item.sop_store.pages.get_pages",
		args: { sop },
	});
	if (!sizes || $wrapper.data("sop-key") !== key) return;

	const $open = $(`<button type="button" class="btn btn-primary sop-open">${__(
		"Read in Full Screen"
	)}</button>`).appendTo($wrapper);
	const $viewer = $(`<div class="sop-viewer" tabindex="-1">
		<div class="sop-notice">${__(
			"Press and hold the mouse button here, or hold the Space key, to read. Scroll while holding. Press Esc to close."
		)}</div>
		<div class="sop-error"></div>
	</div>`).appendTo($wrapper);
	$viewer.on("contextmenu dragstart selectstart copy", (e) => e.preventDefault());
	$open.on("click", () => open_full_screen($viewer[0]));

	// Pages load only once the reader holds to read, and as they get near
	const observer = new IntersectionObserver(
		(entries) => {
			for (const { isIntersecting, target } of entries) {
				const page = pages.find(({ canvas }) => canvas === target);
				if (!page) continue;
				page.near = isIntersecting;
			}
			paint();
		},
		{ root: $viewer[0], rootMargin: "600px" }
	);
	pages = sizes.map(([width, height], i) => {
		const canvas = document.createElement("canvas");
		canvas.style.aspectRatio = `${width} / ${height}`;
		$viewer.append(canvas);
		return { canvas, sop, number: i + 1 };
	});
	pages.forEach(({ canvas }) => observer.observe(canvas));
}

async function load_page(page) {
	page.loading = true;
	keys ||= crypto.subtle.generateKey(
		{
			name: "RSA-OAEP",
			modulusLength: 2048,
			publicExponent: new Uint8Array([1, 0, 1]),
			hash: "SHA-256",
		},
		false,
		["decrypt"]
	);
	const { publicKey, privateKey } = await keys;
	const spki = await crypto.subtle.exportKey("spki", publicKey);
	const public_key = btoa(String.fromCharCode(...new Uint8Array(spki)));
	const response = await fetch("/api/method/generate_item.sop_store.pages.get_page", {
		method: "POST",
		headers: { "X-Frappe-CSRF-Token": frappe.csrf_token },
		body: new URLSearchParams({ sop: page.sop, page: page.number, public_key }),
	});
	if (!response.ok) {
		// An alert would not be seen in full screen
		page.canvas
			.closest(".sop-viewer")
			.querySelector(".sop-error").textContent =
			response.status === 429
				? __("Too many SOP pages opened. Please try again in a few minutes.")
				: __("Could not load page {0}. Please refresh.", [page.number]);
		return;
	}
	page.image = await decrypt_image(await response.arrayBuffer(), privateKey);
	paint();
}

// Layout: encrypted AES key (256 bytes), nonce (12 bytes), encrypted JPEG. See pages.py.
async function decrypt_image(data, private_key) {
	const raw_key = await crypto.subtle.decrypt("RSA-OAEP", private_key, data.slice(0, 256));
	const key = await crypto.subtle.importKey("raw", raw_key, "AES-GCM", false, ["decrypt"]);
	const jpeg = await crypto.subtle.decrypt(
		{ name: "AES-GCM", iv: data.slice(256, 268) },
		key,
		data.slice(268)
	);
	return createImageBitmap(new Blob([jpeg], { type: "image/jpeg" }));
}

// The page is only on the canvas while reading, so there is nothing for a script to copy otherwise
function paint() {
	for (const page of pages) {
		const { canvas, image, near } = page;
		if (reading && near && !page.loading) load_page(page);
		if (!image) continue;
		if (reading && near) {
			canvas.width = image.width;
			canvas.height = image.height;
			canvas.getContext("2d").drawImage(image, 0, 0);
		} else {
			canvas.width = canvas.height = 1;
		}
	}
}

function full_screen_element() {
	return document.fullscreenElement || document.webkitFullscreenElement;
}

async function open_full_screen(viewer) {
	const request = viewer.requestFullscreen || viewer.webkitRequestFullscreen;
	try {
		await request.call(viewer);
		viewer.focus();
	} catch {
		frappe.msgprint(__("This device cannot show full screen. Please open the SOP on a computer."));
	}
}

function set_reading(value) {
	value = value && Boolean(full_screen_element());
	if (reading === value) return;
	reading = value;
	document.body.classList.toggle("sop-reading", value);
	paint();
}

function setup_hold_to_read() {
	if (window.sop_hold_to_read) return;
	window.sop_hold_to_read = true;

	const is_open = () => $(".sop-viewer").is(":visible");
	const show = () => set_reading(true);
	const hide = () => set_reading(false);
	const in_viewer = (e) => e.isTrusted && e.target.closest?.(".sop-viewer");

	window.addEventListener("mousedown", (e) => e.button === 0 && in_viewer(e) && show());
	window.addEventListener("touchstart", (e) => in_viewer(e) && show(), { passive: true });
	for (const event of ["mouseup", "touchend", "touchcancel", "blur", "beforeprint"]) {
		window.addEventListener(event, hide);
	}
	for (const event of ["visibilitychange", "fullscreenchange", "webkitfullscreenchange"]) {
		document.addEventListener(event, hide);
	}

	const on_key = (e) => {
		if (!is_open() || !e.isTrusted) return;
		if (e.key === " ") {
			if (e.target.closest("input, textarea, select, button, a, [contenteditable=true]")) return;
			e.preventDefault();
			if (e.type === "keyup") hide();
			else if (!e.repeat) show();
			return;
		}
		const key = (e.key || "").toLowerCase();
		const print = (e.ctrlKey || e.metaKey) && key === "p";
		const web_capture = e.ctrlKey && e.shiftKey && key === "s";
		if (key === "printscreen") {
			// The capture is already on the clipboard, so overwrite it
			navigator.clipboard?.writeText("").catch(() => {});
		}
		if (print || web_capture) {
			e.preventDefault();
			e.stopImmediatePropagation();
		}
		if (print || web_capture || key === "printscreen" || key === "meta") hide();
	};
	window.addEventListener("keydown", on_key, true);
	window.addEventListener("keyup", on_key, true);

	frappe.dom.set_style(`
		.sop-viewer:not(:fullscreen) { display: none; }
		.sop-open { display: block; margin: 40px auto; }
		.sop-error { position: sticky; top: 0; color: #fff; background: var(--red-600); text-align: center; }
		.sop-error:empty { display: none; }
		.sop-viewer { overflow-y: auto; background: var(--gray-900); padding: 16px; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; cursor: pointer; }
		.sop-viewer canvas { display: block; width: 100%; max-width: 900px; margin: 0 auto 16px; background: #000; }
		.sop-reading .sop-viewer canvas { background: #fff; }
		.sop-notice { position: sticky; top: 40vh; height: 0; padding: 0 40px; color: #fff; text-align: center; pointer-events: none; }
		.sop-reading .sop-notice { visibility: hidden; }
		.sop-reader .layout-side-section, .sop-reader .form-footer { display: none !important; }
		@media print { .sop-viewer { display: none !important; } }
	`);
}
