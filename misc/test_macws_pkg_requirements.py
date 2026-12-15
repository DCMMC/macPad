"""Distribution requirements are parsed as data, never evaluated as code."""
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "layout/usr/macOS/bin"))
from macws_apps.requirements import check_version_predicate
sys.path.pop(0)


# Same grammar as the SF Symbols 6.0.1 Distribution, with a synthetic key.
_BODY = """
function InstallationCheck(prefix) {
    if (system.compareVersions(system.version.ProductVersion, '13.0') < 0) {
        my.result.message = system.localizedStringWithFormat('ERROR_A1B2C3D4E5', '13.0');
        my.result.type = 'Fatal';
        return false;
    }
    return true;
}
"""
_UNKNOWN = "此 PKG 需要 macOS 安装器，请下载独立的 .app 或 ZIP 版本"


def distribution(body=_BODY):
    root = ET.fromstring(
        '<installer-gui-script minSpecVersion="1"><options customize="never"/>'
        '<script/><installation-check script="InstallationCheck()"/>'
        '<choice id="manual"><pkg-ref id="demo">#Demo.pkg</pkg-ref></choice>'
        '<script/></installer-gui-script>')
    root[-1].text = body
    return root


class DistributionRequirements(unittest.TestCase):
    def reject(self, root):
        with self.assertRaises(ValueError) as error:
            check_version_predicate(root, "13.4")
        self.assertEqual(str(error.exception), _UNKNOWN)

    def test_script_free_distribution_needs_no_guest_version(self):
        root = ET.fromstring('<installer-gui-script><pkg-ref>#Demo.pkg</pkg-ref></installer-gui-script>')
        self.assertIsNone(check_version_predicate(root, None))

    def test_exact_template_with_optional_empty_script_and_whitespace(self):
        for body in (_BODY, " ".join(_BODY.split()), _BODY.replace(" ", "\t")):
            root = ET.fromstring(ET.tostring(distribution(body)))
            self.assertIsNone(check_version_predicate(root, "13.4"))
            root.remove(root.find("script"))
            self.assertIsNone(check_version_predicate(root, "13"))

    def test_minimum_is_numeric_and_inclusive(self):
        root = distribution(_BODY.replace("13.0", "13.10.2"))
        for guest in ("13.10.2", "13.10.3", "14"):
            self.assertIsNone(check_version_predicate(root, guest))
        for guest in ("13.4", "13.10", "13.10.1", "12.99.9"):
            with self.assertRaisesRegex(ValueError, "需要 macOS 13.10.2"):
                check_version_predicate(root, guest)

    def test_missing_or_malformed_versions(self):
        for text in ("", "0", "013.4", "13.04", "13.", "13..2", "13.4.1.2",
                     "13b2", "１３.４", "123456", "13.4 ", "13.4\n"):
            with self.subTest(version=text):
                self.reject(distribution(_BODY.replace("13.0", text)))
                with self.assertRaises(ValueError):
                    check_version_predicate(distribution(), text)
        for guest in (None, 13, ["13"]):
            with self.assertRaises(ValueError):
                check_version_predicate(distribution(), guest)

    def test_extra_or_altered_code_is_unsupported(self):
        for body in (
                "", " ", _BODY * 2, "other();\n" + _BODY, _BODY + "return true;",
                " " * 2048 + _BODY, _BODY.replace("InstallationCheck", "Different"),
                _BODY.replace("prefix", "prefix,extra"), _BODY.replace("< 0", "<= 0"),
                _BODY.replace("< 0", "< 0 || other()"), _BODY.replace("13.0", "13.1", 1),
                _BODY.replace("ProductVersion", "BuildVersion"), _BODY.replace("Fatal", "Warn"),
                _BODY.replace("return false", "return true"), _BODY.replace("return true", "return\ntrue"),
                _BODY.replace("return false", "other(); return false"),
                _BODY.replace("13.0", "13.0' + other() + '"),
                _BODY.replace("ERROR_A1B2C3D4E5", "ERROR_' + other() + '")):
            with self.subTest(body=body):
                self.reject(distribution(body))

    def test_check_cannot_be_missing_duplicated_or_mixed_with_other_scripts(self):
        for tag in ("installation-check", "script"):
            for operation in ("missing", "duplicate", "nested", "attribute", "namespace", "tail", "child"):
                with self.subTest(tag=tag, operation=operation):
                    root = distribution()
                    node = root.findall(tag)[-1]
                    if operation == "missing":
                        root.remove(node)
                    elif operation == "duplicate":
                        root.append(ET.fromstring(ET.tostring(node)))
                    elif operation == "nested":
                        root.remove(node)
                        root.find("choice").append(node)
                    elif operation == "attribute":
                        node.set("src", "other.js")
                    elif operation == "namespace":
                        node.tag = "{urn:other}" + tag
                    elif operation == "tail":
                        node.tail = "other();"
                    else:
                        ET.SubElement(node, "other")
                    self.reject(root)
        for expression in ("", "Different()", "InstallationCheck(1)", "InstallationCheck() && other()"):
            root = distribution()
            root.find("installation-check").set("script", expression)
            self.reject(root)
        for extra in ('<options require-scripts="true"/>', '<volume-check script="other()"/>',
                      '<scripts><postinstall file="postinstall"/></scripts>', '<preinstall/>'):
            root = distribution()
            root.append(ET.fromstring(extra))
            self.reject(root)
        root = distribution()
        root.find("script").text = "other();"
        self.reject(root)
        self.reject(ET.fromstring("<installer-gui-script><script/></installer-gui-script>"))


if __name__ == "__main__":
    unittest.main()
