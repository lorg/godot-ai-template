extends GutTest

# Guards that read the project's own source and fail when it drifts. Each one is
# here because the bug it catches is silent: nothing errors, nothing crashes, and
# the symptom shows up somewhere unrelated days later.
#
# CONFIGURE THE FOUR CONSTANTS BELOW for your project. Every guard is written to
# be quiet — not to pass — when its constant is empty, so an unconfigured guard
# says so out loud rather than reporting green.

# --- Determinism -------------------------------------------------------------
# Directories whose output must be reproducible from a seed and a command list:
# the rules engine, the services it calls. NOT ui/ — a shader or a tween may use
# the clock and the frame counter freely.
const SCANNED_DIRS := ["res://scripts/core", "res://scripts/services"]

# Banned inside SCANNED_DIRS. Comments are stripped before matching, so an
# explanation mentioning randi() does not trip the guard.
#
#   randi/randf/randomize/RandomNumberGenerator — use a seeded, derived stream,
#     so replaying a seed replays the run
#   Time.*, OS.get_ticks — wall-clock time is not part of a seed
#   hash() — not stable across Godot versions, so anything persisted or seeded
#     with it changes meaning on an engine upgrade
const BANNED_PATTERNS := [
	"randi(", "randf(", "randfn(", "randomize(",
	"RandomNumberGenerator",
	"Time.", "OS.get_ticks",
	"hash(",
]

# --- The player's own saved game ---------------------------------------------
# The `user://` files the real game writes, and the constants that name them.
# Keep in step with STATE_FILES in run_tests.py.
#
# A test that reaches the real path plays over the run somebody left in progress.
# run_tests.py backs these up either side of a run, but a backup is a net, not a
# floor: nothing in tests/ should be aiming at the real path in the first place.
const REAL_SAVE_PATHS := ["user://settings.json"]
const REAL_SAVE_SYMBOLS := ["GameSettings.DEFAULT_PATH"]

# The scene that boots the whole game, and the properties a test must redirect
# before instantiating it. Naming one and forgetting another is the entire
# failure mode — one project had the meta save redirected, the run save left at
# its default, and about a hundred tests writing the player's real run.
const GAME_SCENE_HINT := "main_scene.tscn"
const REQUIRED_REDIRECTS := []   # e.g. ["settings_path", "run_save_path"]

# Variant types and global scope names ClassDB does not cover.
const VARIANT_TYPE_NAMES := [
	"Variant", "Nil", "bool", "int", "float", "String", "StringName",
	"Vector2", "Vector2i", "Vector3", "Vector3i", "Vector4", "Vector4i",
	"Rect2", "Rect2i", "Transform2D", "Transform3D", "Plane", "Quaternion",
	"AABB", "Basis", "Projection", "Color", "NodePath", "RID", "Signal",
	"Callable", "Dictionary", "Array", "PackedByteArray", "PackedInt32Array",
	"PackedInt64Array", "PackedFloat32Array", "PackedFloat64Array",
	"PackedStringArray", "PackedVector2Array", "PackedVector3Array",
	"PackedColorArray", "PackedVector4Array",
]


func _gd_files_under(dir_path: String) -> Array:
	var result := []
	var dir := DirAccess.open(dir_path)
	if dir == null:
		return result  # the directory does not exist yet
	dir.list_dir_begin()
	var entry := dir.get_next()
	while not entry.is_empty():
		var full := dir_path.path_join(entry)
		if dir.current_is_dir():
			if not entry.begins_with("."):
				result.append_array(_gd_files_under(full))
		elif entry.ends_with(".gd"):
			result.append(full)
		entry = dir.get_next()
	dir.list_dir_end()
	return result


func _strip_comments(source: String) -> String:
	var lines := source.split("\n")
	var kept := []
	for line in lines:
		var idx := line.find("#")
		kept.append(line.substr(0, idx) if idx >= 0 else line)
	return "\n".join(kept)


static func _is_ident_char(c: String) -> bool:
	return c == "_" or (c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or (c >= "0" and c <= "9")


func test_deterministic_dirs_avoid_banned_apis():
	var scanned := 0
	for dir_path in SCANNED_DIRS:
		for file_path in _gd_files_under(dir_path):
			scanned += 1
			var source := _strip_comments(FileAccess.get_file_as_string(file_path))
			for pattern in BANNED_PATTERNS:
				var idx := 0
				while true:
					idx = source.find(pattern, idx)
					if idx < 0:
						break
					# Accept only when the match is the tail of a longer
					# identifier: `randi_below(` contains no bare `randi(`, but
					# `s_randi(` does, so the character before it decides.
					var prefixed := idx > 0 and _is_ident_char(source[idx - 1])
					assert_true(prefixed,
						"%s uses banned API '%s'" % [file_path, pattern])
					idx += pattern.length()
	if scanned == 0:
		pending("SCANNED_DIRS name no .gd files yet — set them when the engine "
			+ "code lands, or this guard scans nothing and passes")


func test_no_class_name_shadows_godot_builtin():
	# A class_name that shadows an engine class resolves to whichever the parser
	# reached first, so the same code means different things in two files.
	var class_name_regex := RegEx.new()
	class_name_regex.compile("(?m)^class_name\\s+(\\w+)")
	var checked := 0
	for file_path in _gd_files_under("res://scripts"):
		var source := FileAccess.get_file_as_string(file_path)
		for m in class_name_regex.search_all(source):
			var declared := m.get_string(1)
			checked += 1
			assert_false(ClassDB.class_exists(declared),
				"%s: class_name %s shadows a Godot engine class" % [file_path, declared])
			assert_false(declared in VARIANT_TYPE_NAMES,
				"%s: class_name %s shadows a Variant type" % [file_path, declared])
	if checked == 0:
		pending("no class_name declarations under res://scripts yet")


# Two test SCRIPTS that write the same user:// file are two PROCESSES that write
# it, because the parallel runner shares one Godot user data directory across
# every worker. They save and delete underneath each other, and a save that does
# temp-then-rename lands on a file that is no longer there — reported as "rename
# failed", in whichever of the two happened to lose the race. It fails perhaps
# one run in six, which reads as a flaky test rather than as two scripts fighting
# over a filename.
func test_no_two_test_scripts_share_a_user_path():
	var owners := {}   # user:// path -> the scripts that write it
	var scanned := 0
	for file_path in _gd_files_under("res://tests"):
		var file := FileAccess.open(file_path, FileAccess.READ)
		if file == null:
			continue
		var source := _strip_comments(file.get_as_text())
		file.close()
		scanned += 1
		var regex := RegEx.new()
		regex.compile('"(user://[^"]+)"')
		for m in regex.search_all(source):
			var path := m.get_string(1)
			# A suffix is the same file: "x.json" and "x.json.tmp" are one owner.
			for suffix in [".tmp", ".bak"]:
				if path.ends_with(suffix):
					path = path.substr(0, path.length() - suffix.length())
			if not owners.has(path):
				owners[path] = []
			if not owners[path].has(file_path):
				owners[path].append(file_path)
	assert_gt(scanned, 0, "the guard actually read the test suite")

	var shared := []
	var keys := owners.keys()
	keys.sort()   # a Dictionary's order is not stable; the report must be
	for path in keys:
		if owners[path].size() > 1:
			shared.append("%s written by %s" % [path, ", ".join(owners[path])])
	assert_eq(shared, [],
		"every user:// path belongs to exactly one test script, or the parallel "
		+ "workers race over it")


func test_no_test_script_writes_the_players_real_save():
	if REAL_SAVE_PATHS.is_empty() and REAL_SAVE_SYMBOLS.is_empty():
		pending("REAL_SAVE_PATHS is unset — name the game's real save files here")
		return
	var offenders := []
	var scanned := 0
	for file_path in _gd_files_under("res://tests"):
		if file_path.get_file() == "test_determinism_guards.gd":
			continue   # this guard has to spell out the names it forbids
		var file := FileAccess.open(file_path, FileAccess.READ)
		if file == null:
			continue
		var source := _strip_comments(file.get_as_text())
		file.close()
		scanned += 1
		for literal in REAL_SAVE_PATHS:
			if source.contains('"%s' % literal):
				offenders.append("%s names %s" % [file_path, literal])
		for symbol in REAL_SAVE_SYMBOLS:
			if source.contains(symbol):
				offenders.append("%s uses %s" % [file_path, symbol])
	assert_gt(scanned, 0, "the guard actually read the test suite")
	offenders.sort()
	assert_eq(offenders, [],
		"tests must use their own user:// path, never the player's real save")


# The redirect has to be complete, not merely present. Asking for all of them
# wherever the game scene is built is what turns "I remembered one" into a
# failing test instead of a hundred tests quietly writing the real save.
func test_every_script_that_loads_the_game_scene_redirects_every_save():
	if REQUIRED_REDIRECTS.is_empty():
		pending("REQUIRED_REDIRECTS is unset — name the save-path properties a "
			+ "test must override before instantiating " + GAME_SCENE_HINT)
		return
	var checked := 0
	for file_path in _gd_files_under("res://tests"):
		var file := FileAccess.open(file_path, FileAccess.READ)
		if file == null:
			continue
		var source := _strip_comments(file.get_as_text())
		file.close()
		if not source.contains(GAME_SCENE_HINT):
			continue
		if not source.contains("instantiate()"):
			continue   # names the scene without ever building it
		checked += 1
		for property in REQUIRED_REDIRECTS:
			assert_true(source.contains(property),
				"%s instantiates the game but never redirects %s"
				% [file_path, property])
	if checked == 0:
		pending("no test script instantiates " + GAME_SCENE_HINT + " yet")
