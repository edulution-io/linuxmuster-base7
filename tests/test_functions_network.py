#!/usr/bin/python3
#
# Filename     : test_functions_network.py
# Description  : Regression tests for isValidHostIpv4()'s subnet-aware
#                validation.
# Signed-off by: thomas@linuxmuster.net
# Assisted by  : Claude
# Date         : 20261124
#
"""
Regression tests for linuxmuster_base7.functions.network.isValidHostIpv4().

Background: the original implementation rejected any address whose first or
last octet was 0 or > 254, guessing at network/broadcast addresses without
knowing the subnet's actual prefix length - correct only by coincidence for
/24 subnets (see issue #205, reported on the 7.4 beta-test forum thread).
isValidHostIpv4() now takes an optional `subnet` argument: without it, it's
a syntax check only; with it, it computes the real network/broadcast
addresses via netaddr and also rejects addresses outside the subnet.
"""

import pytest

environment = pytest.importorskip('environment', reason='requires linuxmuster-common (environment.py) on sys.path')

from linuxmuster_base7.functions import isValidHostIpv4, validateDeviceRow  # noqa: E402
from linuxmuster_base7.functions import network  # noqa: E402


@pytest.mark.parametrize('ip, expected', [
    ('10.16.100.1', True),
    ('0.0.0.0', True),
    ('255.255.255.255', True),
    # regression cases for #205: without a subnet, whether an address ending
    # in .0/.255 is a network/broadcast address is unknowable
    ('10.0.0.0', True),
    ('10.0.0.255', True),
    ('10.0.1.255', True),
    # still-invalid syntax (note: IPy's parser accepts legacy 3-part
    # shorthand like '10.16.100' as '10.16.0.100' - pre-existing behavior,
    # unrelated to this fix, not tested here)
    ('10.16.100.1.2', False),
    ('10.16.100.256', False),
    ('10.16.100.abc', False),
    ('', False),
    (None, False),
])
def test_no_subnet_is_syntax_only(ip, expected):
    assert isValidHostIpv4(ip) == expected


@pytest.mark.parametrize('ip, subnet, expected', [
    # ordinary /24: only the two boundary addresses are invalid
    ('10.0.0.1', '10.0.0.0/24', True),
    ('10.0.0.254', '10.0.0.0/24', True),
    ('10.0.0.0', '10.0.0.0/24', False),    # network address
    ('10.0.0.255', '10.0.0.0/24', False),  # broadcast address
    # larger subnet (#205's counterexamples from the forum): .0/.255
    # mid-range are ordinary hosts, only the subnet's real boundaries aren't
    ('10.0.0.255', '10.0.0.0/23', True),
    ('10.0.1.0', '10.0.0.0/23', True),
    ('10.0.0.0', '10.0.0.0/23', False),    # network address
    ('10.0.1.255', '10.0.0.0/23', False),  # broadcast address
    # smaller subnet: invalid addresses aren't octet-aligned at all
    ('10.0.0.65', '10.0.0.64/26', True),
    ('10.0.0.126', '10.0.0.64/26', True),
    ('10.0.0.64', '10.0.0.64/26', False),  # network address
    ('10.0.0.127', '10.0.0.64/26', False),  # broadcast address
    # outside the subnet entirely
    ('10.0.5.1', '10.0.0.0/24', False),
    # /31 point-to-point: no broadcast concept, both addresses are usable
    ('10.0.0.0', '10.0.0.0/31', True),
    ('10.0.0.1', '10.0.0.0/31', True),
])
def test_subnet_aware_network_broadcast_check(ip, subnet, expected):
    assert isValidHostIpv4(ip, subnet) == expected


def test_malformed_subnet_rejects():
    assert isValidHostIpv4('10.0.0.1', 'not-a-subnet') is False


def _device_row(group='raum101', hostname='pc01', mac='AA:BB:CC:DD:EE:01', ip='10.0.0.11'):
    return ['room', hostname, group, mac, ip, '', '', '', '', '', '1']


@pytest.mark.parametrize('school', ['default-school', 'abc'])
def test_valid_group_is_accepted(school):
    is_valid, device = validateDeviceRow(_device_row('raum101'), school)
    assert is_valid is True
    assert device['group'] == 'raum101'


@pytest.mark.parametrize('group', ['win11_edu', 'raum_101', '_raum101', 'raum101_', 'win11-efi_2'])
@pytest.mark.parametrize('school', ['default-school', 'abc'])
def test_group_with_single_underscore_is_accepted(group, school):
    is_valid, device = validateDeviceRow(_device_row(group), school)
    assert is_valid is True
    assert device['group'] == group


@pytest.mark.parametrize('group', ['abc__raum101', 'raum__101', '__raum101', 'raum101__', 'a___b'])
@pytest.mark.parametrize('school', ['default-school', 'abc'])
def test_group_with_separator_is_rejected(group, school):
    assert validateDeviceRow(_device_row(group), school) == (False, None)


def test_rejected_group_does_not_modify_the_row():
    row = _device_row('abc__raum101')
    validateDeviceRow(row, 'abc')
    assert row == _device_row('abc__raum101')


@pytest.fixture
def logdir(tmp_path, monkeypatch):
    monkeypatch.setattr(environment, 'LOGDIR', str(tmp_path), raising=False)
    return tmp_path


@pytest.mark.parametrize('school', ['default-school', 'abc'])
def test_rejected_group_is_logged(logdir, school):
    validateDeviceRow(_device_row('raum__101', hostname='pc01'), school)
    log = (logdir / 'import-devices.log').read_text()
    host = 'pc01' if school == 'default-school' else 'abc-pc01'
    assert 'WARNING' in log
    assert f'Skipping device {host}' in log
    assert "group 'raum__101'" in log
    assert f'school {school}' in log


def test_valid_group_is_not_logged(logdir):
    validateDeviceRow(_device_row('raum101'))
    assert not (logdir / 'import-devices.log').exists()


def test_unwritable_log_does_not_break_the_rejection(monkeypatch):
    monkeypatch.setattr(environment, 'LOGDIR', '/nonexistent/dir', raising=False)
    assert validateDeviceRow(_device_row('raum__101')) == (False, None)


# filterDevices(): devices with DHCP instead of a fixed ip

@pytest.fixture
def devices(monkeypatch):
    monkeypatch.setattr(network, 'getSubnetArray', lambda fieldnrs='': [['10.0.0.0/16'], ['10.1.0.0/24']])
    return [
        {'hostname': 'fixed', 'ip': '10.0.10.1', 'pxe': '1'},
        {'hostname': 'other', 'ip': '10.1.0.5', 'pxe': '1'},
        {'hostname': 'outside', 'ip': '192.168.0.5', 'pxe': '1'},
        {'hostname': 'dhcp', 'ip': 'DHCP', 'pxe': '1'},
        {'hostname': 'dhcp-nopxe', 'ip': 'DHCP', 'pxe': '0'},
    ]


@pytest.mark.parametrize('subnet, pxeflag, expected', [
    # the links and groups of LINBO: every device with a pxe flag
    ('all', '1,2,3', ['fixed', 'other', 'dhcp']),
    ('all', '', ['fixed', 'other', 'dhcp', 'dhcp-nopxe']),
    # the dhcp declarations: a DHCP device belongs to no single subnet, or it
    # would be declared twice
    ('10.0.0.0/16', '', ['fixed']),
    ('DHCP', '', ['dhcp', 'dhcp-nopxe']),
    ('', '', ['fixed', 'other', 'outside', 'dhcp', 'dhcp-nopxe']),
])
def test_filter_devices_with_dhcp(devices, subnet, pxeflag, expected):
    assert [d['hostname'] for d in network.filterDevices(devices, subnet, pxeflag)] == expected
