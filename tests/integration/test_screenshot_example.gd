extends GutTest

# A worked example of the screenshot path, and the check that it still works.
#
# Screenshots are the only way to verify that a feature LOOKS right, and the
# capture path has several ways to be quietly wrong: a stale frame from the GPU,
# GUT's own runner panel drawn over the thing under test, a headless run where
# there is nothing to capture at all. This test exercises the whole path with
# something whose appearance is known, so a broken capture fails here rather than
# in the middle of a feature.
#
# Screenshots need rendering: `./run_tests.sh --mute --visual`. In headless mode
# the capture returns false and this test still passes, because the suite must
# not fail for running the way CI runs it.

var _canvas: CanvasLayer


func before_each():
	# Something with a known appearance: a coloured field and a label on it.
	# A shot of an empty viewport proves nothing — it looks identical whether the
	# capture worked or returned a blank buffer.
	_canvas = autofree(CanvasLayer.new())
	var field: ColorRect = autofree(ColorRect.new())
	field.color = Color(0.09, 0.11, 0.16)
	field.anchor_right = 1.0
	field.anchor_bottom = 1.0
	_canvas.add_child(field)

	var label: Label = autofree(Label.new())
	label.text = "screenshot path is working"
	label.anchor_right = 1.0
	label.anchor_bottom = 1.0
	label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	field.add_child(label)

	add_child_autofree(_canvas)


func test_a_screenshot_of_a_known_scene_is_captured():
	# Two frames, not one. get_image() returns whatever the GPU last presented,
	# so a single frame can hand back the previous screen entirely.
	await get_tree().process_frame
	await get_tree().process_frame

	var captured := TestHelpers.take_feature_screenshot("screenshot_path_example")

	if not TestHelpers.is_screenshot_available():
		assert_false(captured,
			"headless has nothing to capture, and must say so rather than "
			+ "writing a blank file")
		return

	assert_true(captured, "the capture succeeded")

	# It is on disk, and it is not a one-pixel stub. A capture that "succeeds"
	# and writes 200 bytes is the failure this size check catches.
	var written: String = _newest_screenshot("screenshot_path_example")
	assert_ne(written, "", "the file exists under feature_screenshots/")
	if written.is_empty():
		return
	var file := FileAccess.open(written, FileAccess.READ)
	assert_not_null(file, "the screenshot is readable")
	if file != null:
		var size := file.get_length()
		file.close()
		assert_gt(size, 1000, "the screenshot has actual image data in it")


func _newest_screenshot(prefix: String) -> String:
	var dir := DirAccess.open(TestHelpers.FEATURE_SCREENSHOT_DIR)
	if dir == null:
		return ""
	var best := ""
	dir.list_dir_begin()
	var entry := dir.get_next()
	while not entry.is_empty():
		if entry.begins_with(prefix) and entry.ends_with(".png") and entry > best:
			best = entry
		entry = dir.get_next()
	dir.list_dir_end()
	if best.is_empty():
		return ""
	return TestHelpers.FEATURE_SCREENSHOT_DIR + best
