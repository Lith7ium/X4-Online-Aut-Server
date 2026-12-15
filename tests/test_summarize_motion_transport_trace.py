"""Offline summaries keep host-clock domains and selected binding boundaries."""
import unittest

from summarize_motion_transport_trace import render, summarize


def row(stage, when, *, sequence=1, window=3, observer=None, capture=1.0):
    return {'stage': stage, 'monotonic_s': when, 'window': window, 'index': 1077,
            'generation': 'private wire id', 'sequence': sequence, 'source_capture_s': capture,
            'observer_index': observer, 'unused': 'private address or position'}


class MotionTransportSummaryTests(unittest.TestCase):
    def setUp(self):
        self.traces = {
            'source': {'overwritten': 1, 'rows': [
                row('source_selected', 1.03), row('source_write_started', 1.05),
                row('source_selected', 1.06, sequence=2)]},
            'provider': {'overwritten': 0, 'rows': [
                row('provider_accepted', 500.0), row('provider_write_started', 500.05, observer=1080),
                row('provider_write_started', 500.01, observer=1081)]},
            'observer': {'overwritten': 0, 'rows': [row('observer_decoded', 1.15, observer=1080)]},
        }
        self.source_clock = {'clock': 'linux-monotonic', 'boot_id': 'private boot id', 'namespace': [1, 2],
                             'offsets': ['monotonic', '0', '0'], 'pid': 12, 'verified_native_seat': 1077}
        self.observer_clock = dict(self.source_clock, pid=13, verified_native_seat=1080)

    def test_requires_shared_clock_witness_for_end_to_end_and_residual(self):
        result = summarize(self.traces, 1077, 1080)
        self.assertFalse(result['same_client_clock'])
        self.assertEqual(len(result['measurements']), 4)
        result = summarize(self.traces, 1077, 1080, source_clock=self.source_clock,
                           observer_clock=dict(self.observer_clock, namespace=[2, 3]))
        self.assertFalse(result['same_client_clock'])
        result = summarize(self.traces, 1077, 1080, source_clock=self.source_clock,
                           observer_clock=self.observer_clock)
        self.assertAlmostEqual(result['measurements']['Capture to source write start']['median'], 50)
        self.assertAlmostEqual(result['measurements']['Native source capture to observer decode, shared clock']['median'], 150)
        self.assertAlmostEqual(result['measurements']['Source write start to observer decode, shared clock']['median'], 100)
        self.assertAlmostEqual(result['measurements']['Source to observer minus measured provider interval']['median'], 50)
        self.assertEqual(result['stages']['provider_write_started'], 1)
        self.assertEqual(result['unmatched']['source_selected → source_write_started'], 1)
        self.assertEqual(result['overwritten']['source'], 1)
        self.assertNotIn('private', render(result))

    def test_capture_to_decode_requires_one_matching_source_write(self):
        self.traces['source']['rows'].append(row('source_write_started', 1.051))
        self.traces['observer']['rows'].append(row('observer_decoded', 1.2, sequence=2, observer=1080))
        result = summarize(self.traces, 1077, 1080, source_clock=self.source_clock,
                           observer_clock=self.observer_clock)
        self.assertEqual(result['measurements']['Native source capture to observer decode, shared clock']['paired'], 0)

    def test_rejects_duplicate_endpoint_and_different_capture_or_window(self):
        self.traces['provider']['rows'].append(row('provider_write_started', 500.06, observer=1080))
        self.traces['observer']['rows'] = [row('observer_decoded', 1.15, observer=1080, window=4)]
        result = summarize(self.traces, 1077, 1080, source_clock=self.source_clock,
                           observer_clock=self.observer_clock)
        self.assertEqual(result['ambiguous']['provider_write_started'], 1)
        self.assertEqual(result['unmatched']['provider_write_started → observer_decoded'], 1)
        self.assertEqual(result['measurements']['Provider acceptance to observer write start']['paired'], 0)
        self.assertEqual(result['measurements']['Source to observer minus measured provider interval']['paired'], 0)
        result = summarize(self.traces, 1077, 1080, capture_start=1.1)
        self.assertTrue(all(count == 0 for count in result['stages'].values()))
        self.assertEqual(result['overwritten']['source'], 1)
