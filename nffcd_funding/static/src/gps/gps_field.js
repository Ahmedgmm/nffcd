import { Component, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";

/** Char field «الموقع (GPS)»: one button reads the phone/browser location. */
export class NffcdFundingGpsField extends Component {
    static template = "nffcd_funding.GpsField";
    props = useProps(standardFieldProps);

    setup() {
        this.notification = useService("notification");
    }

    get value() {
        return this.props.record.data[this.props.name] || "";
    }

    get mapUrl() {
        return `https://www.google.com/maps?q=${encodeURIComponent(this.value)}`;
    }

    capture() {
        if (!navigator.geolocation) {
            this.notification.add(_t("الجهاز ده مش بيدعم تحديد الموقع."), { type: "warning" });
            return;
        }
        navigator.geolocation.getCurrentPosition(
            (pos) => {
                const value = `${pos.coords.latitude.toFixed(6)},${pos.coords.longitude.toFixed(6)}`;
                this.props.record.update({ [this.props.name]: value });
            },
            () => {
                this.notification.add(
                    _t("مقدرناش نحدد الموقع. اسمح للمتصفح بالوصول للموقع وجرب تاني."),
                    { type: "warning" }
                );
            },
            { enableHighAccuracy: true, timeout: 15000 }
        );
    }
}

registry.category("fields").add("nffcd_funding_gps", {
    component: NffcdFundingGpsField,
    supportedTypes: ["char"],
});
