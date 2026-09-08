// Copyright Epic Games, Inc. All Rights Reserved.

using UnrealBuildTool;

public class PluginEditor : ModuleRules
{
	public PluginEditor(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[] {
			"Core",
			"UnrealEd"
		});

		PrivateDependencyModuleNames.AddRange(new string[] {
			"PluginModule"
		});
	}
}
