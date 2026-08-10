class_name TestHelpers

# Test Helper Functions
# This file contains utility functions commonly used across test files

## Tree Processing Helpers

# Process the entire tree with a custom delta time, useful for simulating physics steps
static func process_tree_with_delta(root: Node, delta: float) -> void:
	# Depth-first so children see parent state first
	for child in root.get_children():
		process_tree_with_delta(child, delta)
	if root.has_method("_process"):
		root._process(delta)

# Process physics for the entire tree with a custom delta time
static func physics_process_tree_with_delta(root: Node, delta: float) -> void:
	# Depth-first so children see parent state first
	for child in root.get_children():
		physics_process_tree_with_delta(child, delta)
	if root.has_method("_physics_process"):
		root._physics_process(delta)

## Memory Management Helpers

# Clean up all nodes in specific groups to prevent memory leaks
static func cleanup_groups(groups: Array[String]) -> void:
	for group_name in groups:
		var nodes = Engine.get_main_loop().get_nodes_in_group(group_name)
		for node in nodes:
			if is_instance_valid(node):
				node.queue_free()

# Clean up common game object groups
# Extend this list as the game grows and spawns transient objects in groups
static func cleanup_common_game_objects() -> void:
	cleanup_groups([])

# Helper function to recursively collect all nodes in the tree
static func _collect_all_nodes(node: Node, result: Array) -> void:
	if not is_instance_valid(node):
		return
	result.append(node)
	for child in node.get_children():
		_collect_all_nodes(child, result)

## Timing Helpers

# Deprecated: Use simulate_until, simulate_for, or wait_until_or_timeout instead
static func wait_frames(frames: int) -> void:
	for i in range(frames):
		await Engine.get_main_loop().process_frame

# Deprecated: Use simulate_until, simulate_for, or wait_until_or_timeout instead
static func wait_time(time_seconds: float, fps: int = 60) -> void:
	var frames = int(time_seconds * fps)
	await wait_frames(frames)

## Condition-Based Waiting Helpers

# Simulate physics on nodes each frame until condition is true or max_frames reached.
# Returns true if condition was met, false if timed out.
# sim_callables: Array of Callables to call each frame (e.g., [node._physics_process.bind(delta)])
# condition: Callable that returns bool -- stop when true
# max_frames: maximum frames before giving up (default 120)
static func simulate_until(
	sim_callables: Array,
	condition: Callable,
	max_frames: int = 120
) -> bool:
	for i in range(max_frames):
		for sim_callable in sim_callables:
			sim_callable.call()
		await Engine.get_main_loop().process_frame
		if condition.call():
			return true
	return false

# Simulate physics for exactly N frames, calling per_frame_callback each frame.
# Use when you need to collect data or cannot express an early-exit condition.
static func simulate_for(
	sim_callables: Array,
	frames: int,
	per_frame_callback: Callable = Callable()
) -> void:
	for i in range(frames):
		for sim_callable in sim_callables:
			sim_callable.call()
		await Engine.get_main_loop().process_frame
		if per_frame_callback.is_valid():
			per_frame_callback.call()

# Wait process frames until condition is true or max_frames reached.
# No simulation -- just waits for the engine to process.
# Returns true if condition was met, false if timed out.
static func wait_until_or_timeout(
	condition: Callable,
	max_frames: int = 120
) -> bool:
	for i in range(max_frames):
		await Engine.get_main_loop().process_frame
		if condition.call():
			return true
	return false

## Assertion Helpers

# Assert that a node is properly freed and removed from scene tree
static func assert_node_freed(node: Node, message: String = "") -> void:
	if message.is_empty():
		message = "Node should be freed"
	assert(not is_instance_valid(node) or node.get_parent() == null, message)

# Assert that no nodes exist in specified groups
static func assert_groups_empty(groups: Array[String]) -> void:
	for group_name in groups:
		var nodes = Engine.get_main_loop().get_nodes_in_group(group_name)
		assert(nodes.is_empty(), "Group '%s' should be empty but contains %d nodes" % [group_name, nodes.size()])

## Test State Helpers

# Reset common game state for consistent test conditions
static func reset_game_state() -> void:
	# Clear all common groups
	cleanup_common_game_objects()

	# Reset any global game state if needed
	# This can be extended as the game grows

	# Wait a frame for cleanup to process
	await Engine.get_main_loop().process_frame

## File Loading Helpers

# Load a scene with error checking
static func load_scene_safe(path: String) -> PackedScene:
	var scene = load(path) as PackedScene
	assert(scene != null, "Failed to load scene: %s" % path)
	return scene

# Load a script with error checking
static func load_script_safe(path: String) -> Script:
	var script = load(path) as Script
	assert(script != null, "Failed to load script: %s" % path)
	return script

## Math Helpers

# Check if two floating point values are approximately equal
static func approximately_equal(a: float, b: float, tolerance: float = 0.001) -> bool:
	return abs(a - b) <= tolerance

# Assert that two floats are approximately equal
static func assert_approximately_equal(a: float, b: float, tolerance: float = 0.001, message: String = "") -> void:
	if message.is_empty():
		message = "Values should be approximately equal: %f vs %f (tolerance: %f)" % [a, b, tolerance]
	assert(approximately_equal(a, b, tolerance), message)

## Game Flow Helpers

# Put helpers here for the multi-step journeys a test has to make but is not
# about: walking out of a shop, getting past a tutorial, forcing a specific
# random offer onto the table. A test about what an item DOES must not also be a
# test of whether that item happened to be offered — so the forcing goes here,
# once, rather than being copied into every test that needs it.


## Screenshot Helpers

const FEATURE_SCREENSHOT_DIR = "res://feature_screenshots/"

# Take a screenshot and save it to feature_screenshots/
# Returns true if successful, false if in headless mode (no rendering available)
# Usage: TestHelpers.take_feature_screenshot("my_feature")
# Will create: feature_screenshots/my_feature_2025-01-17_15-30-45.png
static func take_feature_screenshot(feature_name: String) -> bool:
	# Ensure directory exists
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(FEATURE_SCREENSHOT_DIR))

	# Try to use ScreenshotManager autoload if available
	var manager = Engine.get_main_loop().get_root().get_node_or_null("ScreenshotManager")
	if manager and manager.has_method("take_screenshot"):
		var screenshot_path = _generate_screenshot_path(feature_name)
		return manager.take_screenshot(screenshot_path)

	# Fallback: try to capture directly from viewport
	return _take_screenshot_direct(feature_name)

# Take a screenshot with a custom path
static func take_screenshot_to_path(full_path: String) -> bool:
	var manager = Engine.get_main_loop().get_root().get_node_or_null("ScreenshotManager")
	if manager and manager.has_method("take_screenshot"):
		return manager.take_screenshot(full_path)
	return _take_screenshot_direct_to_path(full_path)

# Check if screenshot capture is available (not in headless mode)
static func is_screenshot_available() -> bool:
	# Check if we're in headless mode - can't take screenshots
	if DisplayServer.get_name() == "headless":
		return false

	var viewport = Engine.get_main_loop().get_root().get_viewport()
	if not viewport:
		return false

	# Check viewport size - in headless mode this might be 0,0
	var viewport_size = viewport.get_visible_rect().size
	if viewport_size.x <= 0 or viewport_size.y <= 0:
		return false

	var texture = viewport.get_texture()
	if not texture:
		return false
	# Avoid calling get_image() in headless mode as it can cause errors
	return true

# Generate a timestamped screenshot path for a feature
static func _generate_screenshot_path(feature_name: String) -> String:
	var datetime = Time.get_datetime_dict_from_system()
	var timestamp = "%04d-%02d-%02d_%02d-%02d-%02d" % [
		datetime.year, datetime.month, datetime.day,
		datetime.hour, datetime.minute, datetime.second
	]
	return FEATURE_SCREENSHOT_DIR + feature_name + "_" + timestamp + ".png"

# Direct screenshot capture without ScreenshotManager
static func _take_screenshot_direct(feature_name: String) -> bool:
	var path = _generate_screenshot_path(feature_name)
	return _take_screenshot_direct_to_path(path)

# GUT draws its own runner over the top-right of the canvas, which is exactly
# where a game's HUD or sidebar tends to live -- so anything under it cannot be
# verified in a screenshot at all. It is hidden for the capture and restored
# straight after, so the shot is of the game and nothing else.
static func _hide_test_runner_gui() -> Array:
	var hidden := []
	for child in Engine.get_main_loop().get_root().get_children():
		if String(child.scene_file_path).contains("addons/gut"):
			# Its own CanvasLayer only, and no deeper: a CanvasLayer draws
			# regardless of an ancestor's visibility so hiding the runner
			# node is not enough -- but the test script (and therefore the
			# scene under test) is a SIBLING of that layer, so anything
			# recursive hides the game along with the panel.
			for layer in child.get_children():
				if layer is CanvasLayer and layer.visible:
					layer.visible = false
					hidden.append(layer)
	return hidden


static func _take_screenshot_direct_to_path(path: String) -> bool:
	# Check if we're in headless mode - can't take screenshots
	if DisplayServer.get_name() == "headless":
		return false

	var viewport = Engine.get_main_loop().get_root().get_viewport()
	if not viewport:
		push_warning("Screenshot: No viewport available")
		return false

	var texture = viewport.get_texture()
	if not texture:
		push_warning("Screenshot: No viewport texture available (headless mode?)")
		return false

	# Check viewport size - in headless mode this might be 0,0
	var viewport_size = viewport.get_visible_rect().size
	if viewport_size.x <= 0 or viewport_size.y <= 0:
		return false

	# Draw the CURRENT scene before reading it back. get_image() returns
	# whatever the GPU last presented, which can be several frames stale —
	# that is how a shot of one screen ends up showing the previous one.
	var hidden := _hide_test_runner_gui()
	RenderingServer.force_draw(false)

	var image = texture.get_image()
	for node in hidden:
		node.visible = true
	if not image:
		push_warning("Screenshot: Could not get viewport image (headless mode?)")
		return false

	# Ensure parent directory exists
	var dir_path = path.get_base_dir()
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(dir_path))

	var error = image.save_png(path)
	if error != OK:
		push_error("Screenshot: Failed to save to " + path)
		return false

	print("Screenshot saved: " + path)
	return true
