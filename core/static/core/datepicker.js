// fivie takvimi: tarayıcının tarih seçicisi yerine sitenin temasında, Türkçe, pazartesiyle başlayan küçük takvim.
// Kullanım: x-data="fivieDatePicker('2026-12-05', '2026-12-05')"  (seçili gün, seçilebilecek son gün)
window.fivieDatePicker = function (value, max) {
  const MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"];
  const WEEKDAYS = ["Pazar", "Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi"];
  const parse = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const today = max ? parse(max) : new Date();
  const yesterday = iso(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1));

  return {
    open: false,
    value: value || "",
    max: iso(today),
    view: null,
    init() {
      const base = this.value ? parse(this.value) : today;
      this.view = new Date(base.getFullYear(), base.getMonth(), 1);
    },
    get label() {
      if (!this.value) return "Tarih seç";
      const d = parse(this.value);
      const day = `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
      if (this.value === this.max) return `Bugün · ${day}`;
      if (this.value === yesterday) return `Dün · ${day}`;
      return `${day}, ${WEEKDAYS[d.getDay()]}`;
    },
    get title() { return `${MONTHS[this.view.getMonth()]} ${this.view.getFullYear()}`; },
    get canNext() { return iso(new Date(this.view.getFullYear(), this.view.getMonth() + 1, 1)) <= this.max; },
    get cells() {
      const y = this.view.getFullYear(), m = this.view.getMonth();
      const offset = (new Date(y, m, 1).getDay() + 6) % 7; // pazartesi ilk gün
      const out = [];
      for (let i = 0; i < offset; i++) out.push({ blank: true, key: `b${i}` });
      const days = new Date(y, m + 1, 0).getDate();
      for (let d = 1; d <= days; d++) {
        const s = iso(new Date(y, m, d));
        out.push({ key: s, d, s, future: s > this.max, today: s === this.max, picked: s === this.value,
                   name: `${d} ${MONTHS[m]} ${y}` });
      }
      return out;
    },
    toggle() {
      if (!this.open) this.init();
      this.open = !this.open;
    },
    move(n) { this.view = new Date(this.view.getFullYear(), this.view.getMonth() + n, 1); },
    moveYear(n) {
      const v = new Date(this.view.getFullYear() + n, this.view.getMonth(), 1);
      if (iso(v) <= this.max) this.view = v;
    },
    pick(s) { if (s <= this.max) { this.value = s; this.open = false; } },
    pickToday() { this.pick(this.max); },
    pickYesterday() { this.pick(yesterday); },
  };
};
