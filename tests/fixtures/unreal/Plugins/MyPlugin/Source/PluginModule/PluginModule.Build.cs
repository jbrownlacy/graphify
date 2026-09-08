// Copyright Epic Games, Inc. All Rights Reserved.

using UnrealBuildTool;

public class PluginModule : ModuleRules
{
	public PluginModule(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[] {
			"Core",
			"CoreUObject",
			"Engine"
		});
	}
}
