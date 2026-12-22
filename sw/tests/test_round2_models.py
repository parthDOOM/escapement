"""Held-out round 2's bus models check themselves: each drives its model from a scripted
stand-in for the chip, decodes a clean run and catches faults planted in it."""

from escmodels import dmx_source, hd44780, hdlc, i2s, iolink, iso7816, joybus, knx, mdio, midi_source, profibus, rcmm, sdi12, smbus, ssi, tm1637


def test_i2s_receiver_selftest():
    assert i2s.selftest() == []


def test_sdi12_recorder_selftest():
    assert sdi12.selftest() == []


def test_mdio_phy_selftest():
    assert mdio.selftest() == []


def test_iso7816_card_selftest():
    assert iso7816.selftest() == []


def test_hdlc_selftest():
    assert hdlc.selftest() == []


def test_smbus_device_selftest():
    assert smbus.selftest() == []


def test_dmx_source_selftest():
    assert dmx_source.selftest() == []


def test_midi_source_selftest():
    assert midi_source.selftest() == []


def test_tm1637_selftest():
    assert tm1637.selftest() == []


def test_hd44780_selftest():
    assert hd44780.selftest() == []


def test_ssi_encoder_selftest():
    assert ssi.selftest() == []


def test_knx_bus_selftest():
    assert knx.selftest() == []


def test_iolink_master_selftest():
    assert iolink.selftest() == []


def test_joybus_device_selftest():
    assert joybus.selftest() == []


def test_rcmm_receiver_selftest():
    assert rcmm.selftest() == []


def test_profibus_station_selftest():
    assert profibus.selftest() == []
