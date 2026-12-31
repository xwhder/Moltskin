"""Map exit IP / country to browser language and deterministic spoofed coordinates."""

from __future__ import annotations

import hashlib
import math

from . import config, workbench_location

_COUNTRY_LANGUAGES = {
    "US": "en-US", "CA": "en-US", "PH": "en-US", "PR": "en-US",
    "GB": "en-GB", "AU": "en-GB", "NZ": "en-GB", "IE": "en-GB",
    "SG": "en-GB", "IN": "en-GB", "MY": "en-GB", "ZA": "en-GB", "HK": "zh-TW",
    "CN": "zh-CN", "TW": "zh-TW", "MO": "zh-TW",
    "JP": "ja-JP", "KR": "ko-KR",
    "DE": "de-DE", "AT": "de-DE", "CH": "de-DE",
    "FR": "fr-FR", "BE": "fr-FR", "LU": "fr-FR", "MC": "fr-FR",
    "ES": "es-ES", "MX": "es-ES", "AR": "es-ES", "CO": "es-ES", "CL": "es-ES", "PE": "es-ES",
    "BR": "pt-BR", "PT": "pt-BR",
    "IT": "it-IT",
    "RU": "ru-RU", "BY": "ru-RU", "KZ": "ru-RU", "UA": "ru-RU",
    "NL": "nl-NL", "PL": "pl-PL", "TR": "tr-TR",
    "VN": "vi-VN", "TH": "th-TH", "ID": "id-ID",
    "AE": "ar-SA", "SA": "ar-SA", "QA": "ar-SA", "KW": "ar-SA", "EG": "ar-SA",
    "SE": "en-GB", "NO": "en-GB", "DK": "en-GB", "FI": "en-GB", "IL": "en-US",
    "CZ": "en-GB", "SK": "en-GB", "HU": "en-GB", "RO": "en-GB", "BG": "en-GB",
    "GR": "en-GB", "HR": "en-GB", "SI": "en-GB", "RS": "en-GB", "IS": "en-GB",
    "LT": "en-GB", "LV": "en-GB", "EE": "en-GB", "CY": "en-GB", "MT": "en-GB",
    "NG": "en-GB", "KE": "en-GB", "PK": "en-GB", "BD": "en-GB", "LK": "en-GB",
    "EC": "es-ES", "UY": "es-ES", "PY": "es-ES", "BO": "es-ES", "VE": "es-ES",
    "CR": "es-ES", "PA": "es-ES", "DO": "es-ES", "GT": "es-ES",
    "MA": "fr-FR", "DZ": "fr-FR", "TN": "fr-FR",
    "JO": "ar-SA", "LB": "ar-SA", "OM": "ar-SA", "BH": "ar-SA",
    "GE": "ru-RU", "AM": "ru-RU", "AZ": "ru-RU", "UZ": "ru-RU",
    # Expanded ISO-3166 coverage (strictly within config.CHROMIUM_BROWSER_LANGUAGES)
    "SC": "en-GB", "MU": "en-GB", "MV": "en-GB", "NP": "en-GB", "BT": "en-GB",
    "MM": "en-GB", "KH": "en-GB", "LA": "en-GB", "MN": "en-GB", "BN": "en-GB",
    "TL": "en-GB", "FJ": "en-GB", "PG": "en-GB", "GU": "en-US", "KP": "ko-KR",
    "IR": "en-GB", "IQ": "ar-SA", "SY": "ar-SA", "YE": "ar-SA", "PS": "ar-SA",
    "AF": "en-GB", "TJ": "ru-RU", "TM": "ru-RU", "KG": "ru-RU", "MD": "ru-RU",
    "AL": "en-GB", "BA": "en-GB", "ME": "en-GB", "MK": "en-GB",
    "FO": "en-GB", "GI": "en-GB", "AD": "es-ES", "LI": "de-DE", "SM": "it-IT", "VA": "it-IT",
    "GH": "en-GB", "TZ": "en-GB", "ET": "en-GB", "UG": "en-GB", "RW": "fr-FR",
    "SN": "fr-FR", "CI": "fr-FR", "CM": "fr-FR", "CG": "fr-FR", "CD": "fr-FR",
    "MG": "fr-FR", "RE": "fr-FR", "AO": "pt-BR", "MZ": "pt-BR",
    "ZM": "en-GB", "ZW": "en-GB", "BW": "en-GB", "NA": "en-GB",
    "SD": "ar-SA", "LY": "ar-SA",
    "HN": "es-ES", "NI": "es-ES", "SV": "es-ES", "CU": "es-ES",
    "BZ": "en-US", "JM": "en-GB", "TT": "en-GB", "BS": "en-US", "BB": "en-GB",
    "HT": "fr-FR", "AW": "nl-NL", "CW": "nl-NL", "SR": "nl-NL",
    "BM": "en-GB", "KY": "en-GB", "GY": "en-GB", "NC": "fr-FR", "PF": "fr-FR",
}

_LANGUAGE_FALLBACKS = {
    "en": ("en-US", "en-GB"),
    "zh": ("zh-CN", "zh-TW"),
    "ja": ("ja-JP",),
    "ko": ("ko-KR",),
    "de": ("de-DE",),
    "fr": ("fr-FR",),
    "es": ("es-ES",),
    "pt": ("pt-BR",),
    "it": ("it-IT",),
    "ru": ("ru-RU",),
    "nl": ("nl-NL",),
    "pl": ("pl-PL",),
    "tr": ("tr-TR",),
    "vi": ("vi-VN",),
    "th": ("th-TH",),
    "id": ("id-ID",),
    "ar": ("ar-SA",),
}


_COUNTRY_TIMEZONES = {
    "US": "America/New_York", "CA": "America/Toronto", "MX": "America/Mexico_City",
    "BR": "America/Sao_Paulo", "AR": "America/Argentina/Buenos_Aires",
    "CL": "America/Santiago", "CO": "America/Bogota", "PE": "America/Lima",
    "GB": "Europe/London", "IE": "Europe/Dublin", "PT": "Europe/Lisbon",
    "DE": "Europe/Berlin", "FR": "Europe/Paris", "NL": "Europe/Amsterdam",
    "BE": "Europe/Brussels", "LU": "Europe/Luxembourg", "CH": "Europe/Zurich",
    "AT": "Europe/Vienna", "ES": "Europe/Madrid", "IT": "Europe/Rome",
    "PL": "Europe/Warsaw", "SE": "Europe/Stockholm", "NO": "Europe/Oslo",
    "DK": "Europe/Copenhagen", "FI": "Europe/Helsinki", "MC": "Europe/Monaco",
    "RU": "Europe/Moscow", "BY": "Europe/Minsk", "UA": "Europe/Kyiv", "TR": "Europe/Istanbul",
    "JP": "Asia/Tokyo", "KR": "Asia/Seoul", "CN": "Asia/Shanghai",
    "HK": "Asia/Hong_Kong", "TW": "Asia/Taipei", "MO": "Asia/Macau",
    "SG": "Asia/Singapore", "MY": "Asia/Kuala_Lumpur", "TH": "Asia/Bangkok",
    "VN": "Asia/Ho_Chi_Minh", "ID": "Asia/Jakarta", "PH": "Asia/Manila",
    "IN": "Asia/Kolkata", "KZ": "Asia/Almaty",
    "AE": "Asia/Dubai", "SA": "Asia/Riyadh", "QA": "Asia/Qatar",
    "KW": "Asia/Kuwait", "IL": "Asia/Jerusalem", "EG": "Africa/Cairo",
    "ZA": "Africa/Johannesburg", "AU": "Australia/Sydney", "NZ": "Pacific/Auckland",
    "PR": "America/Puerto_Rico",
    "CZ": "Europe/Prague", "SK": "Europe/Bratislava", "HU": "Europe/Budapest",
    "RO": "Europe/Bucharest", "BG": "Europe/Sofia", "GR": "Europe/Athens",
    "HR": "Europe/Zagreb", "SI": "Europe/Ljubljana", "RS": "Europe/Belgrade",
    "IS": "Atlantic/Reykjavik", "LT": "Europe/Vilnius", "LV": "Europe/Riga",
    "EE": "Europe/Tallinn", "CY": "Asia/Nicosia", "MT": "Europe/Malta",
    "NG": "Africa/Lagos", "KE": "Africa/Nairobi", "PK": "Asia/Karachi",
    "BD": "Asia/Dhaka", "LK": "Asia/Colombo",
    "EC": "America/Guayaquil", "UY": "America/Montevideo", "PY": "America/Asuncion",
    "BO": "America/La_Paz", "VE": "America/Caracas", "CR": "America/Costa_Rica",
    "PA": "America/Panama", "DO": "America/Santo_Domingo", "GT": "America/Guatemala",
    "MA": "Africa/Casablanca", "DZ": "Africa/Algiers", "TN": "Africa/Tunis",
    "JO": "Asia/Amman", "LB": "Asia/Beirut", "OM": "Asia/Muscat", "BH": "Asia/Bahrain",
    "GE": "Asia/Tbilisi", "AM": "Asia/Yerevan", "AZ": "Asia/Baku", "UZ": "Asia/Tashkent",
    # Expanded ISO-3166 coverage (verified against zoneinfo.available_timezones())
    "SC": "Indian/Mahe", "MU": "Indian/Mauritius", "MV": "Indian/Maldives",
    "NP": "Asia/Kathmandu", "BT": "Asia/Thimphu", "MM": "Asia/Yangon",
    "KH": "Asia/Phnom_Penh", "LA": "Asia/Vientiane", "MN": "Asia/Ulaanbaatar",
    "BN": "Asia/Brunei", "TL": "Asia/Dili", "FJ": "Pacific/Fiji",
    "PG": "Pacific/Port_Moresby", "GU": "Pacific/Guam", "KP": "Asia/Pyongyang",
    "IR": "Asia/Tehran", "IQ": "Asia/Baghdad", "SY": "Asia/Damascus",
    "YE": "Asia/Aden", "PS": "Asia/Hebron", "AF": "Asia/Kabul",
    "TJ": "Asia/Dushanbe", "TM": "Asia/Ashgabat", "KG": "Asia/Bishkek",
    "MD": "Europe/Chisinau", "AL": "Europe/Tirane", "BA": "Europe/Sarajevo",
    "ME": "Europe/Podgorica", "MK": "Europe/Skopje",
    "FO": "Atlantic/Faroe", "GI": "Europe/Gibraltar", "AD": "Europe/Andorra",
    "LI": "Europe/Vaduz", "SM": "Europe/San_Marino", "VA": "Europe/Vatican",
    "GH": "Africa/Accra", "TZ": "Africa/Dar_es_Salaam", "ET": "Africa/Addis_Ababa",
    "UG": "Africa/Kampala", "RW": "Africa/Kigali", "SN": "Africa/Dakar",
    "CI": "Africa/Abidjan", "CM": "Africa/Douala", "CG": "Africa/Brazzaville",
    "CD": "Africa/Kinshasa", "MG": "Indian/Antananarivo", "RE": "Indian/Reunion",
    "AO": "Africa/Luanda", "MZ": "Africa/Maputo", "ZM": "Africa/Lusaka",
    "ZW": "Africa/Harare", "BW": "Africa/Gaborone", "NA": "Africa/Windhoek",
    "SD": "Africa/Khartoum", "LY": "Africa/Tripoli",
    "HN": "America/Tegucigalpa", "NI": "America/Managua", "SV": "America/El_Salvador",
    "CU": "America/Havana", "BZ": "America/Belize", "JM": "America/Jamaica",
    "TT": "America/Port_of_Spain", "BS": "America/Nassau", "BB": "America/Barbados",
    "HT": "America/Port-au-Prince", "AW": "America/Aruba", "CW": "America/Curacao",
    "SR": "America/Paramaribo", "BM": "Atlantic/Bermuda", "KY": "America/Cayman",
    "GY": "America/Guyana", "NC": "Pacific/Noumea", "PF": "Pacific/Tahiti",
}


def timezone_for_country(country: str | None) -> str:
    if not country or not isinstance(country, str):
        return ""
    tz = _COUNTRY_TIMEZONES.get(country.strip().upper(), "")
    return tz if (tz and config.valid_browser_timezone(tz)) else ""


def locale_for_country(country: str | None, locale: str | None = None) -> str:
    if locale in config.CHROMIUM_BROWSER_LANGUAGES:
        return locale
    if country:
        mapped = _COUNTRY_LANGUAGES.get(country.upper())
        if mapped:
            return mapped
    if locale:
        language = locale.replace("_", "-").split("-", 1)[0].lower()
        for candidate in _LANGUAGE_FALLBACKS.get(language, ()):
            if candidate in config.CHROMIUM_BROWSER_LANGUAGES:
                return candidate
    return ""


def parse_loc_pair(loc: str | None) -> tuple[float, float] | None:
    if not loc or not isinstance(loc, str) or "," not in loc:
        return None
    raw_lat, _, raw_lon = loc.partition(",")
    try:
        lat = float(raw_lat.strip())
        lon = float(raw_lon.strip())
    except ValueError:
        return None
    if math.isfinite(lat) and -90.0 <= lat <= 90.0 and math.isfinite(lon) and -180.0 <= lon <= 180.0:
        return lat, lon
    return None


def country_and_timezone_for_ip(ip: str | None) -> tuple[str, str]:
    """Resolve approximate (country_code, timezone) for an exit IP using offline MaxMind DB (0 network I/O)."""
    if not ip or not isinstance(ip, str):
        return "", ""
    try:
        record = workbench_location.lookup(ip.strip())
    except Exception:  # noqa: BLE001
        return "", ""
    country = str(record.get("country") or "").strip().upper()
    tz = str(record.get("timezone") or "").strip()
    if tz and not config.valid_browser_timezone(tz):
        tz = ""
    return country, tz


def coordinates_for_ip(ip: str | None) -> tuple[float, float] | None:
    """Resolve approximate (latitude, longitude) for an exit IP using offline MaxMind DB."""
    if not ip or not isinstance(ip, str):
        return None
    try:
        record = workbench_location.lookup(ip.strip())
    except Exception:  # noqa: BLE001
        return None
    return parse_loc_pair(record.get("loc"))


def coordinates_for_profile_proxy(proxy: dict, profile_id: str) -> tuple[float, float, float] | None:
    latitude, longitude = proxy.get("latitude"), proxy.get("longitude")
    coords = None
    if latitude is not None and longitude is not None:
        coords = parse_loc_pair(f"{latitude},{longitude}")
    if coords is None:
        coords = coordinates_for_ip(proxy.get("exit_ip"))
    return jitter_coordinates(*coords, profile_id) if coords is not None else None


def jitter_coordinates(
    latitude: float,
    longitude: float,
    profile_id: str,
) -> tuple[float, float, float]:
    """Apply stable per-profile micro-jitter (~150m-550m) so multiple profiles
    sharing the same city/subnet proxy do not report identical 6-decimal GPS coordinates.
    """
    digest = hashlib.sha256(f"moltskin-geo-jitter:{profile_id}:{latitude:.4f},{longitude:.4f}".encode()).digest()
    u1 = int.from_bytes(digest[0:4], "big") / 0xFFFFFFFF
    u2 = int.from_bytes(digest[4:8], "big") / 0xFFFFFFFF
    u3 = int.from_bytes(digest[8:12], "big") / 0xFFFFFFFF

    # Polar offset: radius 0.0015 deg (~165m) to 0.0048 deg (~530m), uniform angle.
    radius_deg = 0.0015 + u1 * 0.0033
    angle = u2 * 2.0 * math.pi
    dlat = radius_deg * math.sin(angle)
    cos_lat = max(0.2, math.cos(math.radians(latitude)))
    dlon = (radius_deg * math.cos(angle)) / cos_lat

    lat = max(-89.9999, min(89.9999, round(latitude + dlat, 6)))
    lon = ((longitude + dlon + 180.0) % 360.0) - 180.0
    lon = round(lon, 6)
    accuracy = round(18.0 + u3 * 24.0, 1)
    return lat, lon, accuracy
