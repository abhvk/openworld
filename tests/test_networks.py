import unittest

from openworld.services.networks import parse_wifi_networks, _infer_band, _profiles, _parse_arp


SAMPLE = r"""
There is 1 network currently visible.

SSID 1 : Office-WiFi
    Network type            : Infrastructure
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : 10:20:30:40:50:60
         Signal             : 87%
         Radio type         : 802.11ac
         Channel            : 44
         Basic rates (Mbps) : 6 12 24
         Other rates (Mbps) : 9 18 36 48 54
    BSSID 2                 : 10:20:30:40:50:61
         Signal             : 51%
         Radio type         : 802.11n
         Channel            : 6
         Basic rates (Mbps) : 1 2
         Other rates (Mbps) : 5.5 11
SSID 2 :
    Network type            : Infrastructure
    Authentication          : Open
    Encryption              : None
    BSSID 1                 : AA:BB:CC:DD:EE:FF
         Signal             : 20%
         Radio type         : 802.11g
         Channel            : 11
"""


class NetworkParserTests(unittest.TestCase):
    def test_parse_networks_and_multiple_bssids(self):
        rows = parse_wifi_networks(SAMPLE)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["ssid"], "Office-WiFi")
        self.assertEqual(len(rows[0]["access_points"]), 2)
        self.assertEqual(rows[0]["access_points"][0]["signal_percent"], 87)
        self.assertEqual(rows[0]["access_points"][0]["band"], "5 GHz (inferred from channel)")
        self.assertEqual(rows[1]["ssid"], "(Hidden network)")
        self.assertEqual(rows[1]["authentication"], "Open")

    def test_band_inference_is_explicit(self):
        self.assertIn("inferred", _infer_band(1))
        self.assertIn("inferred", _infer_band(149))
        self.assertIn("candidate", _infer_band(200))
        self.assertEqual(_infer_band(None), "Not reported")

    def test_profile_names_and_arp_parser(self):
        profiles = _profiles("All User Profile : Home\nGroup Policy Profile : Office")
        self.assertEqual(profiles, ["Home", "Office"])
        arp = _parse_arp("192.168.1.1  00-11-22-33-44-55  dynamic\nInterface: 192.168.1.10")
        self.assertEqual(arp, [{"ip": "192.168.1.1", "mac": "00-11-22-33-44-55", "type": "dynamic"}])


if __name__ == "__main__":
    unittest.main()
