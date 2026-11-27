package com.example.fitch;

import android.app.AlertDialog;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.SearchView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.navigation.Navigation;
import androidx.recyclerview.widget.GridLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.google.android.material.chip.Chip;
import com.google.android.material.chip.ChipGroup;
import com.google.android.material.floatingactionbutton.FloatingActionButton;

import java.util.ArrayList;
import java.util.List;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragWardrobe extends Fragment {

    private RecyclerView recyclerView;
    private AdaptWardrobe adapter;

    // Initialize lists immediately to avoid null pointer exceptions
    private List<ClothingItem> entireList = new ArrayList<>();
    private List<ClothingItem> displayedList = new ArrayList<>();

    private String currentCategory = "ALL";
    private String currentSearch = "";

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_wardrobe, container, false);

        recyclerView = view.findViewById(R.id.recyclerViewWardrobe);
        recyclerView.setLayoutManager(new GridLayoutManager(getContext(), 2));

        adapter = new AdaptWardrobe(displayedList, new AdaptWardrobe.OnItemListener() {
            @Override
            public void onEditClick(ClothingItem item) {
                // Bundle existing item data to pass to FragAddItem for editing
                Bundle bundle = new Bundle();
                bundle.putInt("item_id", item.getId());
                bundle.putString("item_name", item.getItemName());
                bundle.putString("item_category", item.getCategory());
                bundle.putString("item_color", item.getPrimaryColor());
                bundle.putString("item_pattern", item.getPattern());
                bundle.putInt("item_formality", item.getFormality());
                bundle.putInt("item_warmth", item.getWarmth());
                bundle.putBoolean("item_waterproof", item.isWaterproof());
                bundle.putString("item_image_uri", item.getImageUri());

                Navigation.findNavController(requireView()).navigate(R.id.navigation_add_item, bundle);
            }

            @Override
            public void onDeleteClick(ClothingItem item) {
                // Show "Are you sure?" confirmation dialog
                new AlertDialog.Builder(requireContext())
                        .setTitle("Delete Item")
                        .setMessage("Are you sure you want to delete " + item.getItemName() + "?")
                        .setPositiveButton("Delete", (dialog, which) -> {
                            deleteItemFromBackend(item.getId());
                        })
                        .setNegativeButton("Cancel", null)
                        .show();
            }
        });
        recyclerView.setAdapter(adapter);

        FloatingActionButton addItem = view.findViewById(R.id.addItem);
        addItem.setOnClickListener(v -> {
            Navigation.findNavController(v).navigate(R.id.navigation_add_item);
        });

        Button btnLogout = view.findViewById(R.id.btnLogout);
        btnLogout.setOnClickListener(v -> {
            AuthManager.clearToken(getContext());
            Navigation.findNavController(v).navigate(R.id.navigation_login);
        });

        // Fetch data from backend on startup
        fetchWardrobeItemsFromBackend();

        // Listen for when an item is successfully added, then re-fetch from backend
        getParentFragmentManager().setFragmentResultListener("addItemRequestKey", getViewLifecycleOwner(), (requestKey, bundle) -> {
            fetchWardrobeItemsFromBackend();
        });

        SearchView searchView = view.findViewById(R.id.searchView);
        searchView.setOnQueryTextListener(new SearchView.OnQueryTextListener() {
            @Override
            public boolean onQueryTextSubmit(String query) {
                currentSearch = query;
                filterClothes();
                return true;
            }

            @Override
            public boolean onQueryTextChange(String newText) {
                currentSearch = newText;
                filterClothes();
                return true;
            }
        });

        ChipGroup chipGroup = view.findViewById(R.id.chipGroupCategories);
        chipGroup.setOnCheckedChangeListener((group, checkedId) -> {
            Chip chip = group.findViewById(checkedId);
            if (chip != null) {
                currentCategory = chip.getText().toString();
            } else {
                currentCategory = "ALL";
            }
            filterClothes();
        });

        return view;
    }

    @Override
    public void onResume() {
        super.onResume();
        fetchWardrobeItemsFromBackend();
    }

    private void fetchWardrobeItemsFromBackend() {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

        apiService.getItems(null).enqueue(new Callback<List<ClothingItem>>() {
            @Override
            public void onResponse(Call<List<ClothingItem>> call, Response<List<ClothingItem>> response) {
                if (response.isSuccessful() && response.body() != null) {
                    if (isAdded() && getActivity() != null) {
                        requireActivity().runOnUiThread(() -> {
                            entireList.clear();
                            entireList.addAll(response.body());
                            filterClothes(); // Re-apply filters and update RecyclerView
                        });
                    }
                } else {
                    if (isAdded() && getActivity() != null) {
                        requireActivity().runOnUiThread(() -> {
                            if (response.code() == 401) {
                                AuthManager.clearToken(getContext());
                                if (getView() != null) {
                                    Navigation.findNavController(getView()).navigate(R.id.navigation_login);
                                }
                            } else {
                                Toast.makeText(getContext(), "Failed to load wardrobe: " + response.code(), Toast.LENGTH_SHORT).show();
                            }
                        });
                    }
                }
            }

            @Override
            public void onFailure(Call<List<ClothingItem>> call, Throwable t) {
                t.printStackTrace();
                if (isAdded() && getActivity() != null) {
                    requireActivity().runOnUiThread(() -> {
                        Toast.makeText(getContext(), "Network error: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                    });
                }
            }
        });
    }

    private void deleteItemFromBackend(int itemId) {
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);
        apiService.deleteItem(itemId).enqueue(new Callback<Void>() {
            @Override
            public void onResponse(Call<Void> call, Response<Void> response) {
                if (response.isSuccessful()) {
                    Toast.makeText(getContext(), "Item deleted", Toast.LENGTH_SHORT).show();
                    fetchWardrobeItemsFromBackend(); // Refresh list
                } else {
                    Toast.makeText(getContext(), "Failed to delete item", Toast.LENGTH_SHORT).show();
                }
            }

            @Override
            public void onFailure(Call<Void> call, Throwable t) {
                Toast.makeText(getContext(), "Network error: " + t.getMessage(), Toast.LENGTH_SHORT).show();
            }
        });
    }

    private void filterClothes() {
        displayedList.clear();

        for (ClothingItem item : entireList) {
            boolean matchCategory = currentCategory.equalsIgnoreCase("ALL") || item.getCategory().equalsIgnoreCase(currentCategory);
            boolean matchSearch = item.getItemName().toLowerCase().contains(currentSearch.toLowerCase()) || item.getCategory().toLowerCase().contains(currentSearch.toLowerCase());

            if (matchCategory && matchSearch) {
                displayedList.add(item);
            }
        }
        adapter.notifyDataSetChanged();
    }
}