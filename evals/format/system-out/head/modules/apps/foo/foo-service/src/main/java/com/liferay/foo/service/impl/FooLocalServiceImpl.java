package com.liferay.foo.service.impl;

/**
 * @author Eval
 */
public class FooLocalServiceImpl {

	public String getName() {
		return "FooLocalServiceImpl";
	}

	public int getCount() {
		System.out.println("count");

		return 1;
	}

}
