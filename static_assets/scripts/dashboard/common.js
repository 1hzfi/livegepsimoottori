const makeFieldRandomizable = (id) => {
	u(id)
		.parent()
		.find(".form-text")
		.addClass("text-nowrap text-end")
		.text("")
		.append(
			'<button class="randomize_btn btn btn-info btn-sm py-1 px-2" type="button"><i class="fa-solid fa-shuffle"></i> Randomize</button>',
		);
	u(".randomize_btn").on("click", function (e) {
		e.preventDefault();
		const target = u(this).closest(":has(.form-control)").find(".form-control");
		let result = "";
		const characters = "23456789abcdefghijkmnpqrstuvwxyz";
		const charactersLength = characters.length;
		for (let i = 0; i < 6; i++) {
			result += characters.charAt(Math.floor(Math.random() * charactersLength));
		}
		target.val(result);
		target.trigger("blur");
	});
};

const makeFieldNowable = (el) => {
	const localTimeDisplay = u(el)
		.parent()
		.find(".form-text")
		.addClass("text-nowrap text-end")
		.append(
			'<button class="set_time_now_btn btn btn-info btn-sm py-1 px-2" type="button"><i class="fa-solid fa-clock"></i> Set Now</button>',
		);
	u(el)
		.parent()
		.find(".set_time_now_btn")
		.on("click", function (e) {
			e.preventDefault();
			const target = u(this).closest(":has(input)").find("input");
			target.val(dayjs().local().format("YYYY-MM-DD HH:mm:ss"));
			target.trigger("change");
		});
};

const makeTimeFieldClearable = (el) => {
	const localTimeDisplay = u(el)
		.parent()
		.find(".form-text")
		.addClass("text-nowrap text-end")
		.append(
			'<button class="set_time_null_btn btn btn-info btn-sm py-1 px-2 ms-1" type="button"><i class="fa-solid fa-xmark"></i> Clear</button>',
		);
	u(el)
		.parent()
		.find(".set_time_null_btn")
		.on("click", function (e) {
			e.preventDefault();
			const target = u(this).closest(":has(input)").find("input");
			target.val("");
			target.trigger("change");
		});
};

const makeTextAreasAutoGrow = () => {
	u("textarea").wrap('<div class="grow-wrap"/>');
	u("textarea").each((el) => {
		el.addEventListener("input", (e) => {
			e.target.parentNode.dataset.replicatedValue = e.target.value;
		});
		u(el).trigger("input");
	});
};

(() => {
	u(".external-link").on("click", (e) => {
		const link = u(e.target).closest("a").attr("href");
		e.preventDefault();
		const confirmation = window.confirm(
			"You are about to exit the dashboard, continue?",
		);
		if (confirmation) {
			window.open(link);
		}
	});
})();

document.addEventListener("readystatechange", (event) => {
	if (document.readyState === "complete") {
		const prev_focused = sessionStorage.getItem("focused_element");
		if (prev_focused) {
			document.getElementById(`${prev_focused}`)?.focus();
		} else {
			const auto_focus = document.getElementsByClassName(".auto_focus");
			if (auto_focus.length) {
				auto_focus?.[0].focus();
			}
		}

		window.addEventListener("beforeunload", (e) => {
			sessionStorage.setItem("scroll_pos", window.scrollY);
			sessionStorage.setItem("scroll_url", window.location.href);
			sessionStorage.setItem("focused_element", document.activeElement.id);
		});
	}
});

document.addEventListener("DOMContentLoaded", (event) => {
	const scroll_pos = sessionStorage.getItem("scroll_pos");
	if (scroll_pos) {
		if (sessionStorage.getItem("scroll_url") === window.location.href) {
			window.scrollTo({ left: 0, top: scroll_pos, behavior: "instant" });
		}
		sessionStorage.removeItem("scroll_pos");
	}
});
