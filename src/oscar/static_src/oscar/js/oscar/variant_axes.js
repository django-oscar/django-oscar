/**
 * Variant axes of the add to basket form of a parent product.
 *
 * The form renders one control per axis (a select, or radios in a project's
 * own template) and a hidden `child_id` input. Its `data-variant-axes`
 * attribute holds `AddToBasketForm.variant_axes_data`, which says what every
 * axis offers and which value every child has for each axis:
 *
 * @typedef {{key: string, label: string}} AxisValue
 * @typedef {{field: string, name: string, values: AxisValue[]}} Axis
 * @typedef {{child_id: number, is_available_to_buy: boolean,
 *            values: Object<string, string>}} Child
 * @typedef {{axes: Axis[], children: Child[]}} VariantAxesData
 * @typedef {Object<string, string>} Selection  Field name to the key of the
 *     chosen value, "" when nothing is chosen.
 *
 * The axes work as cascading selects: what an axis offers depends on what is
 * chosen in the axes before it, so there are no dead ends. Choosing a value
 * clears the choices after it that no longer fit, and nothing before it is ever
 * blocked. The chosen child's id ends up in `child_id`.
 *
 * Every form on the page is bound when this module loads. Forms added later
 * are bound with `init(element)`. A `variant-axes:change` event bubbles from
 * the form when it is bound, which is before `DOMContentLoaded`, when the
 * browser restores or resets the form, and after every change, with
 *
 *   detail.child      the chosen child, or null (the object from the data, so
 *                     it holds whatever `get_variant_child_extra_data` added)
 *   detail.selection  the Selection
 *   detail.cleared    the fields that were cleared because they no longer fit
 *
 * so a site can update prices, images and so on.
 */

const fieldsOf = (data) => data.axes.map((axis) => axis.field);

/**
 * The children that have the chosen value for each of `fields`. Fields with
 * nothing chosen match every child.
 *
 * @param {VariantAxesData} data
 * @param {Selection} selection
 * @param {string[]} [fields]  Defaults to all the axes.
 * @returns {Child[]}
 */
function candidates(data, selection, fields = fieldsOf(data)) {
    return data.children.filter((child) =>
        fields.every(
            (field) => !selection[field] || child.values[field] === selection[field]
        )
    );
}

/**
 * The keys of the values of `field` that lead to a child that can be bought,
 * given what is chosen in the axes before it.
 *
 * @param {VariantAxesData} data
 * @param {Selection} selection
 * @param {string} field
 * @returns {string[]}
 */
function availableKeys(data, selection, field) {
    const fields = fieldsOf(data);
    const before = fields.slice(0, fields.indexOf(field));
    const keys = candidates(data, selection, before)
        .filter((child) => child.is_available_to_buy)
        .map((child) => child.values[field]);
    return [...new Set(keys)];
}

/**
 * The child of a selection that has a value for every axis, or null.
 *
 * @param {VariantAxesData} data
 * @param {Selection} selection
 * @returns {Child|null}
 */
function resolve(data, selection) {
    if (fieldsOf(data).some((field) => !selection[field])) {
        return null;
    }
    return candidates(data, selection)[0] ?? null;
}

const bound = new WeakSet();

/**
 * The control of an axis: a select, or the radios of one name. Gives the
 * choices, the chosen key ("" for none) and a way to clear the choice.
 */
function controlOf(form, field) {
    const found = form.elements.namedItem(field);
    if (!found) {
        return null;
    }
    if (found.tagName === "SELECT") {
        return {
            choices: () => [...found.options],
            value: () => found.value,
            clear: () => {
                found.value = "";
            },
        };
    }
    // One radio is an element, several are a RadioNodeList
    const inputs = found.tagName ? [found] : [...found];
    return {
        choices: () => inputs,
        value: () => inputs.find((input) => input.checked)?.value ?? "",
        clear: () => inputs.forEach((input) => (input.checked = false)),
    };
}

/**
 * Connect the controls of a form to its hidden `child_id` input.
 *
 * @param {HTMLInputElement} childInput  The input with `data-variant-axes`.
 */
export function bind(childInput) {
    const form = childInput.form;
    if (!form || bound.has(childInput)) {
        return;
    }
    const data = JSON.parse(childInput.dataset.variantAxes);
    const fields = fieldsOf(data);
    const controls = fields.map((field) => controlOf(form, field));
    const missing = fields.filter((field, i) => !controls[i]);
    if (missing.length) {
        console.warn("The form has no control for the variant axes:", missing);
        return;
    }
    bound.add(childInput);

    const refresh = () => {
        const selection = {};
        fields.forEach((field, i) => {
            selection[field] = controls[i].value();
        });

        const cleared = [];
        fields.forEach((field, i) => {
            const available = availableKeys(data, selection, field);
            for (const choice of controls[i].choices()) {
                choice.disabled = choice.value !== "" && !available.includes(choice.value);
            }
            if (selection[field] && !available.includes(selection[field])) {
                controls[i].clear();
                selection[field] = "";
                cleared.push(field);
            }
        });

        const child = resolve(data, selection);
        childInput.value = child ? child.child_id : "";
        form.dispatchEvent(
            new CustomEvent("variant-axes:change", {
                bubbles: true,
                detail: { child, selection, cleared },
            })
        );
    };

    form.addEventListener("change", (event) => {
        if (fields.includes(event.target.name)) {
            refresh();
        }
    });

    // Bring `child_id` in line with what the controls show when the browser
    // changes them without a change event: a form reset, going back to the page,
    // and restoring the choices after the page has loaded
    const view = form.ownerDocument.defaultView;
    form.addEventListener("reset", () => setTimeout(refresh, 0));
    view.addEventListener("pageshow", (event) => {
        if (event.persisted) {
            refresh();
        }
    });
    if (form.ownerDocument.readyState !== "complete") {
        view.addEventListener("load", refresh, { once: true });
    }

    refresh();
}

/**
 * Bind the forms below `root` that are not bound yet. Call it with the
 * element after adding a form to the page, for example after an AJAX request.
 * (A `<script>` that comes in with that HTML does not run, so import this
 * module yourself.) A form that cannot be bound is reported on the console and
 * does not stop the others.
 *
 * @param {ParentNode} root
 */
export function init(root = document) {
    root.querySelectorAll("input[data-variant-axes]").forEach((input) => {
        try {
            bind(input);
        } catch (error) {
            console.error("The variant axes of a form could not be set up", error);
        }
    });
}

// A module runs once, when the document is parsed
init();
