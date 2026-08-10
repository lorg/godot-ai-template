extends GutTest

# Basic sanity tests to verify the test infrastructure works.

func test_hello_world():
	var greeting = "hello" + " " + "world"
	assert_eq(greeting, "hello world", "String concatenation should work")

func test_main_scene_loads():
	var scene = TestHelpers.load_scene_safe("res://main_scene.tscn")
	var instance = autofree(scene.instantiate())
	add_child_autofree(instance)
	assert_not_null(instance, "Main scene should instantiate")
