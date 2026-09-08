// Copyright Epic Games, Inc. All Rights Reserved.

#include "GameModule.h"

#define LOCTEXT_NAMESPACE "FMyGameModule"

void FMyGameModule::StartupModule()
{
	// Module startup logic
}

void FMyGameModule::ShutdownModule()
{
	// Module shutdown logic
}

#undef LOCTEXT_NAMESPACE

IMPLEMENT_PRIMARY_GAME_MODULE(FMyGameModule, MyGame, "MyGame");
