package com.example.fitch;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Bundle;
import android.provider.MediaStore;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.SeekBar;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;
import android.content.pm.PackageManager;
import android.Manifest;

import androidx.core.content.FileProvider;
import androidx.fragment.app.Fragment;
import androidx.navigation.Navigation;

import java.io.File;
import java.io.FileOutputStream;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragAddItem extends Fragment {

    private ImageView imgCapturedPreview;
    private TextView imageError;
    private ActivityResultLauncher<Intent> cameraLauncher;
    private ActivityResultLauncher<Intent> galleryLauncher;
    private ActivityResultLauncher<String> requestPermissionLauncher;
    private Bitmap capturedBitmap = null;

    private Spinner userCategory;
    private Spinner userPattern;
    private SeekBar seekBarFormality;
    private SeekBar seekBarWarmth;
    private TextView formalityLabel;
    private TextView warmthLabel;
    private CheckBox cbWaterproof;


    private int editingItemId = -1; // -1 means creating new, otherwise editing this ID
    private Uri photoUri = null;

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_add_item, container, false);

        imgCapturedPreview = view.findViewById(R.id.imgCapturedPreview);
        imageError = view.findViewById(R.id.imageError);
        TextView btnBack = view.findViewById(R.id.btnBack);
        Button btnAddToWardrobe = view.findViewById(R.id.btnAddToWardrobe);
        EditText userItemName = view.findViewById(R.id.userItemName);
        EditText userColor = view.findViewById(R.id.userColor);

        userCategory = view.findViewById(R.id.userCategory);
        userPattern = view.findViewById(R.id.userPattern);
        seekBarFormality = view.findViewById(R.id.seekBarFormality);
        seekBarWarmth = view.findViewById(R.id.seekBarWarmth);
        formalityLabel = view.findViewById(R.id.formalityLabel);
        warmthLabel = view.findViewById(R.id.warmthLabel);
        cbWaterproof = view.findViewById(R.id.cbWaterproof);

        // Populate Category Spinner
        String[] categories = {"Top", "Bottom", "Shoes", "Outerwear"};
        ArrayAdapter<String> catAdapter = new ArrayAdapter<>(requireContext(), android.R.layout.simple_spinner_item, categories);
        catAdapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        userCategory.setAdapter(catAdapter);

        // Populate Pattern Spinner
        String[] patterns = {"SOLID", "STRIPES", "PLAID", "GEOMETRIC", "FLORAL", "GRAPHIC", "DOTTED", "SUBTLE"};
        ArrayAdapter<String> patternAdapter = new ArrayAdapter<>(requireContext(), android.R.layout.simple_spinner_item, patterns);
        patternAdapter.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        userPattern.setAdapter(patternAdapter);

        // Formality Seekbar Listener (1-10)
        seekBarFormality.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar seekBar, int progress, boolean fromUser) {
                int val = progress + 1;
                formalityLabel.setText("Formality (1-10): " + val);
            }

            @Override
            public void onStartTrackingTouch(SeekBar seekBar) {
            }

            @Override
            public void onStopTrackingTouch(SeekBar seekBar) {
            }
        });

        // Warmth Seekbar Listener (1-10)
        seekBarWarmth.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar seekBar, int progress, boolean fromUser) {
                int val = progress + 1;
                warmthLabel.setText("Warmth (1-10): " + val);
            }

            @Override
            public void onStartTrackingTouch(SeekBar seekBar) {
            }

            @Override
            public void onStopTrackingTouch(SeekBar seekBar) {
            }
        });

        // Check if we passed item data for EDIT mode
        if (getArguments() != null && getArguments().containsKey("item_id")) {
            editingItemId = getArguments().getInt("item_id");

            userItemName.setText(getArguments().getString("item_name"));
            userColor.setText(getArguments().getString("item_color"));

            // Set Spinners if values match
            String category = getArguments().getString("item_category");
            if (category != null) {
                for (int i = 0; i < categories.length; i++) {
                    if (categories[i].equalsIgnoreCase(category)) {
                        userCategory.setSelection(i);
                        break;
                    }
                }
            }

            String pattern = getArguments().getString("item_pattern");
            if (pattern != null) {
                for (int i = 0; i < patterns.length; i++) {
                    if (patterns[i].equalsIgnoreCase(pattern)) {
                        userPattern.setSelection(i);
                        break;
                    }
                }
            }

            int formality = getArguments().getInt("item_formality", 5);
            seekBarFormality.setProgress(formality - 1);
            formalityLabel.setText("Formality (1-10): " + formality);

            int warmth = getArguments().getInt("item_warmth", 5);
            seekBarWarmth.setProgress(warmth - 1);
            warmthLabel.setText("Warmth (1-10): " + warmth);

            cbWaterproof.setChecked(getArguments().getBoolean("item_waterproof", false));

            // If an image path was passed previously, load it into preview
            String existingImagePath = getArguments().getString("item_image_uri");
            if (existingImagePath != null && !existingImagePath.isEmpty()) {
                capturedBitmap = BitmapFactory.decodeFile(existingImagePath);
                if (capturedBitmap != null) {
                    imgCapturedPreview.setImageBitmap(capturedBitmap);
                    imageError.setVisibility(View.GONE);
                }
            }

            btnAddToWardrobe.setText("Save Changes");
        }

        // Camera Launcher with File Provider URI
        cameraLauncher = registerForActivityResult(
                new ActivityResultContracts.StartActivityForResult(),
                result -> {
                    if (result.getResultCode() == Activity.RESULT_OK) {
                        try {
                            if (photoUri != null) {
                                capturedBitmap = MediaStore.Images.Media.getBitmap(requireActivity().getContentResolver(), photoUri);
                                imgCapturedPreview.setImageBitmap(capturedBitmap);
                                imageError.setVisibility(View.GONE);
                            }
                        } catch (Exception e) {
                            e.printStackTrace();
                            Toast.makeText(getContext(), "Failed to load captured photo", Toast.LENGTH_SHORT).show();
                        }
                    }
                }
        );

        // Gallery Launcher
        galleryLauncher = registerForActivityResult(
                new ActivityResultContracts.StartActivityForResult(),
                result -> {
                    if (result.getResultCode() == Activity.RESULT_OK && result.getData() != null) {
                        Uri selectedImageUri = result.getData().getData();
                        try {
                            capturedBitmap = MediaStore.Images.Media.getBitmap(requireActivity().getContentResolver(), selectedImageUri);
                            imgCapturedPreview.setImageBitmap(capturedBitmap);
                            imageError.setVisibility(View.GONE);
                        } catch (Exception e) {
                            e.printStackTrace();
                            Toast.makeText(getContext(), "Failed to load image from gallery", Toast.LENGTH_SHORT).show();
                        }
                    }
                }
        );

        // Permission Launcher for Camera
        requestPermissionLauncher = registerForActivityResult(
                new ActivityResultContracts.RequestPermission(),
                isGranted -> {
                    if (isGranted) {
                        openCamera();
                    } else {
                        Toast.makeText(getContext(), "Camera permission is required to take photos", Toast.LENGTH_SHORT).show();
                    }
                }
        );

        // Click image preview to choose between Camera or Gallery
        imgCapturedPreview.setOnClickListener(v -> {
            CharSequence[] options = {"Take Photo", "Choose from Gallery", "Cancel"};
            new AlertDialog.Builder(requireContext())
                    .setTitle("Select Item Photo")
                    .setItems(options, (dialog, item) -> {
                        if (options[item].equals("Take Photo")) {
                            openCamera();
                        } else if (options[item].equals("Choose from Gallery")) {
                            openGallery();
                        } else {
                            dialog.dismiss();
                        }
                    })
                    .show();
        });

        btnBack.setOnClickListener(v -> Navigation.findNavController(v).popBackStack());

        // Add or Update Wardrobe Click
        // Add or Update Wardrobe Click
        btnAddToWardrobe.setOnClickListener(v -> {
            String name = userItemName.getText().toString().trim();
            String category = userCategory.getSelectedItem().toString().toUpperCase();
            String primary_color = userColor.getText().toString().trim();
            String pattern = userPattern.getSelectedItem().toString();
            int formality = seekBarFormality.getProgress() + 1;
            int warmth = seekBarWarmth.getProgress() + 1;
            boolean waterproof = cbWaterproof.isChecked();

            boolean isValid = true;

            // Check if image is captured/selected
            if (capturedBitmap == null) {
                imageError.setVisibility(View.VISIBLE);
                isValid = false;
            } else {
                imageError.setVisibility(View.GONE);
            }

            if (name.isEmpty()) {
                userItemName.setError("Item name is required");
                isValid = false;
            }

            if (primary_color.isEmpty()) {
                userColor.setError("Primary color is required");
                isValid = false;
            }

            if (!isValid) return;

            // Rest of your submission code...
            String imagePath = "";
            try {
                File cacheFile = new File(requireContext().getCacheDir(), "item_" + System.currentTimeMillis() + ".jpg");
                FileOutputStream fos = new FileOutputStream(cacheFile);
                capturedBitmap.compress(Bitmap.CompressFormat.JPEG, 90, fos);
                fos.flush();
                fos.close();
                imagePath = cacheFile.getAbsolutePath();
            } catch (Exception e) {
                e.printStackTrace();
            }

            ClothingItem item = new ClothingItem(name, category, primary_color, pattern, formality, warmth, waterproof);
            item.setImageUri(imagePath);

            ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

            if (editingItemId != -1) {
                // --- EDIT MODE (PUT) ---
                apiService.updateItem(editingItemId, item).enqueue(new Callback<ClothingItem>() {
                    @Override
                    public void onResponse(Call<ClothingItem> call, Response<ClothingItem> response) {
                        if (response.isSuccessful()) {
                            getParentFragmentManager().setFragmentResult("addItemRequestKey", new Bundle());
                            if (isAdded() && getActivity() != null) {
                                requireActivity().runOnUiThread(() -> {
                                    Toast.makeText(getContext(), "Item updated successfully!", Toast.LENGTH_SHORT).show();
                                    Navigation.findNavController(v).popBackStack();
                                });
                            }
                        } else {
                            if (isAdded() && getActivity() != null) {
                                requireActivity().runOnUiThread(() -> {
                                    Toast.makeText(getContext(), "Server error: " + response.code(), Toast.LENGTH_SHORT).show();
                                });
                            }
                        }
                    }

                    @Override
                    public void onFailure(Call<ClothingItem> call, Throwable t) {
                        if (isAdded() && getActivity() != null) {
                            requireActivity().runOnUiThread(() -> {
                                Toast.makeText(getContext(), "Network error: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                            });
                        }
                    }
                });
            } else {
                // --- CREATE MODE (POST) ---
                apiService.addItem(item).enqueue(new Callback<ClothingItem>() {
                    @Override
                    public void onResponse(Call<ClothingItem> call, Response<ClothingItem> response) {
                        if (response.isSuccessful()) {
                            getParentFragmentManager().setFragmentResult("addItemRequestKey", new Bundle());
                            if (isAdded() && getActivity() != null) {
                                requireActivity().runOnUiThread(() -> {
                                    Toast.makeText(getContext(), "Item added to wardrobe!", Toast.LENGTH_SHORT).show();
                                    Navigation.findNavController(v).popBackStack();
                                });
                            }
                        } else {
                            if (isAdded() && getActivity() != null) {
                                requireActivity().runOnUiThread(() -> {
                                    Toast.makeText(getContext(), "Server error: " + response.code(), Toast.LENGTH_SHORT).show();
                                });
                            }
                        }
                    }

                    @Override
                    public void onFailure(Call<ClothingItem> call, Throwable t) {
                        if (isAdded() && getActivity() != null) {
                            requireActivity().runOnUiThread(() -> {
                                Toast.makeText(getContext(), "Network error: " + t.getMessage(), Toast.LENGTH_SHORT).show();
                            });
                        }
                    }
                });
            }
        });
        return view;
    }
    private void openCamera() {
        if (ContextCompat.checkSelfPermission(requireContext(), Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            Intent takePictureIntent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
            try {
                // Create a temporary file to store the camera image
                File photoFile = new File(requireContext().getCacheDir(), "camera_temp_" + System.currentTimeMillis() + ".jpg");
                photoUri = FileProvider.getUriForFile(
                        requireContext(),
                        requireContext().getPackageName() + ".fileprovider",
                        photoFile
                );

                takePictureIntent.putExtra(MediaStore.EXTRA_OUTPUT, photoUri);
                cameraLauncher.launch(takePictureIntent);
            } catch (Exception e) {
                e.printStackTrace();
                Toast.makeText(getContext(), "Unable to open camera", Toast.LENGTH_SHORT).show();
            }
        } else {
            requestPermissionLauncher.launch(Manifest.permission.CAMERA);
        }
    }

    private void openGallery() {
        Intent pickPhotoIntent = new Intent(Intent.ACTION_PICK, MediaStore.Images.Media.EXTERNAL_CONTENT_URI);
        try {
            galleryLauncher.launch(pickPhotoIntent);
        } catch (Exception e) {
            e.printStackTrace();
            Toast.makeText(getContext(), "Unable to open gallery", Toast.LENGTH_SHORT).show();
        }
    }
}