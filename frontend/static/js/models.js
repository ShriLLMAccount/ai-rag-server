// The choice of a provider and one of its models. A provider that may not receive the data is shown, with the reason, and cannot be chosen.
import { state } from "./app.js";
import { fill, h, select } from "./ui.js";

/** ``classification``: the class of the data, or "" if it is not known yet. */
export function modelPicker(classification, value = {}, { empty = "" } = {}) {
  const usable = state.providers.filter((p) => p.enabled);
  const opts = usable.map((p) => {
    const why = classification && !p.approved_classifications.includes(classification) ? ` (not approved for ${classification})` : "";
    return { value: p.id, label: `${p.display_name}${p.locality === "local" ? " · local" : ""}${why}`, disabled: !!why };
  });
  const prov = select([{ value: "", label: empty || "— choose a model —" }, ...opts], value.provider_id || "", { "aria-label": "Provider" });
  const model = h("select", { "aria-label": "Model" });
  const models = () => {
    const p = usable.find((x) => x.id === prov.value);
    const known = ((p && p.models) || []).map((m) => m.id);
    // The model in use stays selectable while the provider cannot be asked for its list: nothing else is chosen silently.
    const kept = p && p.id === value.provider_id && value.model && !known.includes(value.model) ? [value.model] : [];
    fill(model, h("option", { value: "" }, "default model"), ...known.map((id) => h("option", { value: id }, id)),
      ...kept.map((id) => h("option", { value: id }, `${id} (in use, not in the provider's list now)`)));
    model.value = p && p.id === value.provider_id && value.model ? value.model : "";
    model.disabled = !p;
  };
  prov.addEventListener("change", models);
  models();
  return { el: h("div", { class: "row" }, prov, model), get: () => (prov.value ? { provider_id: prov.value, model: model.value || null } : null) };
}
