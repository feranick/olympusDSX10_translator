"""The .dsx holds two StagePosition pairs: the last follows the stage (E2, 2026-12-09)."""
from dsx_translator import dsximage


def test_the_last_stage_position_is_the_stages(tmp_path):
    xml1 = ("<?xml version='1.0'?><Image><StagePositionX>5130313</StagePositionX>"
            "<StagePositionY>-3324688</StagePositionY><ImageDataPerPixelX>5390000</ImageDataPerPixelX></Image>")
    xml2 = ("<?xml version='1.0'?><Stage><StagePositionX>-321250</StagePositionX>"
            "<StagePositionY>-5634375</StagePositionY></Stage>")
    f = tmp_path / "x.dsx"
    f.write_bytes(b"II*\x00" + xml1.encode() + b"\x00junk" + xml2.encode() + b"\x00")
    c = dsximage.conditions(f)
    assert c["stage_x_um"] == -321.25 and c["stage_y_um"] == -5634.375
    assert c["stage_x_um_first"] == 5130.313 and c["stage_y_um_first"] == -3324.688


def test_one_pair_stays_as_it_was(tmp_path):
    f = tmp_path / "y.dsx"
    f.write_bytes(b"II*\x00<?xml version='1.0'?><I><StagePositionX>1000</StagePositionX></I>\x00")
    c = dsximage.conditions(f)
    assert c["stage_x_um"] == 1.0 and "stage_x_um_first" not in c


def test_a_2d_file_with_the_3d_panels_settings_is_not_3d(tmp_path):
    """G6 (2026-12-09): a 2D image carried ZSliceTotal and the Z range of the 3D panel's last settings."""
    from dsx_translator import api
    p = tmp_path / "i.dsx"
    dsximage.write_test(p, {"ZSliceTotal": 3, "ZStartPosition": 40224.0})
    s = api._file_summary({"file": str(p), "conditions": {"ZSliceTotal": 3.0, "ZStartPosition": 40224.0}})
    assert "ZSliceTotal" not in s["conditions"]
    h = tmp_path / "h.dsx"
    import numpy as np
    dsximage.write_test(h, {"ZSliceTotal": 5}, heights=np.zeros((8, 8), dtype=np.uint16))
    assert dsximage.is_3d(h) and not dsximage.is_3d(p)


def test_every_field_is_read_from_its_last_record(tmp_path):
    """2026-12-10 at the DSX: DigitalZoomMagnification recorded 0 then 1, so the zoom read x0.0 at x1.0 (1 x 0) and
    the image was flagged. Every field recorded twice is read from its last record (the first kept when it differs),
    as the records of the two files from that day were."""
    xml1 = ("<?xml version='1.0'?><Image><OpiticalZoomMagnification>1</OpiticalZoomMagnification>"
            "<DigitalZoomMagnification>0</DigitalZoomMagnification><ZoomMagnification>0</ZoomMagnification>"
            "<ObjectiveLensMagnification>0</ObjectiveLensMagnification><AE>true</AE>"
            "<ImageDataPerPixelX>5385028.8918317109</ImageDataPerPixelX></Image>")
    xml2 = ("<?xml version='1.0'?><Lens><DigitalZoomMagnification>1</DigitalZoomMagnification>"
            "<ZoomMagnification>1</ZoomMagnification><ObjectiveLensMagnification>3</ObjectiveLensMagnification>"
            "<AE>true</AE><ImageDataPerPixelX>5385028.8918317109</ImageDataPerPixelX></Lens>")
    f = tmp_path / "z.dsx"
    f.write_bytes(b"II*\x00" + xml1.encode() + b"\x00junk" + xml2.encode() + b"\x00")
    c = dsximage.conditions(f)
    assert c["zoom"] == 1.0 and c["DigitalZoomMagnification"] == 1.0 and c["DigitalZoomMagnification_first"] == 0.0
    assert c["ObjectiveLensMagnification"] == 3.0 and c["ObjectiveLensMagnification_first"] == 0.0
    assert c["AE"] is True and "AE_first" not in c and abs(c["pixel_um"] - 5.385) < 1e-3
